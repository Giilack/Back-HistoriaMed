package com.historiamed.backend.ia;

import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.annotation.Bulkhead;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;
import io.github.resilience4j.ratelimiter.RequestNotPermitted;
import io.github.resilience4j.ratelimiter.annotation.RateLimiter;

/**
 * Protege las llamadas a la IA (Gemini, servicio externo) con tres patrones de Resilience4j. Todo el sistema usa
 * la IA a través de esta clase (es la única implementación de {@link ProveedorIA}): el asistente clínico, la extracción de documentos y la
 * importación masiva.
 * <ul>
 * <li><b>Circuit Breaker</b>: si la IA falla muchas veces seguidas, el circuito se abre (OPEN) y se deja de llamarla;
 * se responde al instante con el fallback. Pasado un tiempo deja pasar unas pocas llamadas de prueba (HALF_OPEN) y,
 * si responden bien, vuelve a la normalidad (CLOSED).</li>
 * <li><b>Rate Limiter</b>: como máximo N consultas por periodo, por debajo del límite de la capa gratuita de
 * Gemini; el exceso se rechaza (HTTP 429) en lugar de gastar la cuota.</li>
 * <li><b>Bulkhead</b>: como máximo N consultas a la IA a la vez. Si la IA se cuelga, solo esos hilos quedan
 * esperando y el resto del sistema (pacientes, citas, atención) sigue respondiendo.</li>
 * </ul>
 * Los tiempos y cantidades no están en el código: se configuran en {@code application.yml} (instancia "gemini") y
 * su estado se consulta en {@code /actuator/circuitbreakers}, {@code /actuator/ratelimiters} y
 * {@code /actuator/bulkheads}.
 * <p>
 * Sin la IA, el sistema sigue funcionando: el médico llena los datos a mano (principio P2: la IA solo propone).
 */
@Component
public class ProveedorIAResiliente implements ProveedorIA {

	/** Nombre de la instancia de Resilience4j en application.yml. */
	public static final String GEMINI = "gemini";

	private static final Logger log = LoggerFactory.getLogger(ProveedorIAResiliente.class);

	private final ProveedorGemini gemini;

	public ProveedorIAResiliente(ProveedorGemini gemini) {
		this.gemini = gemini;
	}

	@Override
	public boolean disponible() {
		return gemini.disponible();
	}

	@Override
	public String modelo() {
		return gemini.modelo();
	}

	@Override
	@CircuitBreaker(name = GEMINI, fallbackMethod = "extraerFallback")
	@RateLimiter(name = GEMINI)
	@Bulkhead(name = GEMINI)
	public String extraerJson(byte[] documento, String mimeType, String instrucciones, Map<String, Object> esquema) {
		return gemini.extraerJson(documento, mimeType, instrucciones, esquema);
	}

	@Override
	@CircuitBreaker(name = GEMINI, fallbackMethod = "responderFallback")
	@RateLimiter(name = GEMINI)
	@Bulkhead(name = GEMINI)
	public String responderJson(String instrucciones, String contenido, Map<String, Object> esquema) {
		return gemini.responderJson(instrucciones, contenido, esquema);
	}

	String extraerFallback(byte[] documento, String mimeType, String instrucciones, Map<String, Object> esquema,
			Throwable causa) {
		throw traducir(causa);
	}

	String responderFallback(String instrucciones, String contenido, Map<String, Object> esquema, Throwable causa) {
		throw traducir(causa);
	}

	/**
	 * Respuesta alternativa (fallback): convierte el rechazo de cada patrón en un mensaje útil para el usuario. Los
	 * tres son {@link LimiteIaException}, así la cola de importación espera y reintenta en vez de dar el documento por
	 * fallido.
	 */
	static RuntimeException traducir(Throwable causa) {
		if (causa instanceof CallNotPermittedException) {
			log.warn("Circuit Breaker de la IA ABIERTO: no se llama a Gemini, se responde con el fallback");
			return new IaSuspendidaException("El servicio de IA está fallando y se suspendió por unos segundos para "
					+ "no hacerle esperar. Puede seguir llenando los datos a mano");
		}
		if (causa instanceof BulkheadFullException) {
			log.warn("Bulkhead de la IA lleno: se rechaza la consulta para proteger al resto del sistema");
			return new IaOcupadaException("Hay muchas consultas a la IA en curso. Intente de nuevo en unos segundos "
					+ "o llene los datos a mano");
		}
		if (causa instanceof RequestNotPermitted) {
			log.warn("Rate Limiter de la IA: se superó el límite de consultas por periodo");
			return new LimiteIaException("Se alcanzó el límite de consultas a la IA por minuto. Intente en unos "
					+ "segundos o llene los datos a mano");
		}
		if (causa instanceof RuntimeException e) {
			return e;
		}
		return new ErrorIaException("No se pudo consultar la IA", causa);
	}

}
