package com.historiamed.backend.ia;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.reset;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.testcontainers.junit.jupiter.Testcontainers;

import com.historiamed.backend.TestcontainersConfiguration;

import io.github.resilience4j.bulkhead.BulkheadRegistry;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import io.github.resilience4j.ratelimiter.RateLimiter;
import io.github.resilience4j.ratelimiter.RateLimiterRegistry;

/**
 * Comprueba los tres patrones de resiliencia sobre la IA con la configuración real de application.yml (solo se
 * acortan los tiempos de espera para que la prueba dure segundos). Gemini se reemplaza por un doble que falla,
 * responde o se queda colgado a voluntad: ninguna prueba llama al servicio real.
 */
@Testcontainers(disabledWithoutDocker = true)
@Import(TestcontainersConfiguration.class)
@SpringBootTest
@TestPropertySource(properties = { "resilience4j.circuitbreaker.instances.gemini.waitDurationInOpenState=1s",
		"resilience4j.ratelimiter.instances.gemini.limitRefreshPeriod=2s" })
class ProveedorIAResilienteTest {

	private static final Map<String, Object> ESQUEMA = Map.of("type", "OBJECT");

	@MockitoBean
	ProveedorGemini gemini;

	@Autowired
	ProveedorIA ia;

	@Autowired
	CircuitBreakerRegistry circuitos;

	@Autowired
	RateLimiterRegistry limites;

	@Autowired
	BulkheadRegistry compartimentos;

	private CircuitBreaker circuito;

	@BeforeEach
	void preparar() {
		circuito = circuitos.circuitBreaker(ProveedorIAResiliente.GEMINI);
		circuito.reset();
		esperarPermisosRenovados();
		when(gemini.disponible()).thenReturn(true);
		when(gemini.modelo()).thenReturn("gemini-prueba");
	}

	@AfterEach
	void limpiar() {
		reset(gemini);
	}

	@Test
	void elSistemaUsaLaIaProtegida() {
		assertThat(ia).isInstanceOf(ProveedorIAResiliente.class);
		assertThat(ia.modelo()).isEqualTo("gemini-prueba");
	}

	@Test
	void conGeminiSanoElCircuitoSigueCerrado() {
		when(gemini.responderJson(anyString(), anyString(), any())).thenReturn("{\"respuesta\":\"ok\"}");

		for (int i = 0; i < 5; i++) {
			assertThat(ia.responderJson("instrucciones", "pregunta", ESQUEMA)).contains("ok");
		}
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.CLOSED);
	}

	@Test
	void siGeminiFallaElCircuitoSeAbreYYaNoSeLeLlama() {
		when(gemini.responderJson(anyString(), anyString(), any()))
			.thenThrow(new ErrorIaException("El servicio de IA no está disponible en este momento (error 503)"));

		// 4 fallas seguidas (minimumNumberOfCalls = 4, failureRateThreshold = 50 %): el circuito se abre
		for (int i = 0; i < 4; i++) {
			assertThatThrownBy(() -> ia.responderJson("instrucciones", "pregunta", ESQUEMA))
				.isExactlyInstanceOf(ErrorIaException.class);
		}
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.OPEN);

		// Con el circuito abierto responde el fallback al instante, sin llamar a Gemini
		for (int i = 0; i < 6; i++) {
			assertThatThrownBy(() -> ia.responderJson("instrucciones", "pregunta", ESQUEMA))
				.isInstanceOf(IaSuspendidaException.class)
				.hasMessageContaining("se suspendió");
		}
		verify(gemini, times(4)).responderJson(anyString(), anyString(), any());
	}

	@Test
	void pasadoElTiempoPruebaEnHalfOpenYSiGeminiVolvioSeCierra() {
		when(gemini.responderJson(anyString(), anyString(), any()))
			.thenThrow(new ErrorIaException("No se pudo conectar con el servicio de IA"));
		for (int i = 0; i < 4; i++) {
			assertThatThrownBy(() -> ia.responderJson("i", "p", ESQUEMA)).isInstanceOf(ErrorIaException.class);
		}
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.OPEN);

		// waitDurationInOpenState (1 s en la prueba): pasa solo a HALF_OPEN
		await().atMost(Duration.ofSeconds(5))
			.until(() -> circuito.getState() == CircuitBreaker.State.HALF_OPEN);

		// Gemini se recupera: las 2 llamadas de prueba salen bien y el circuito se cierra
		reset(gemini);
		when(gemini.responderJson(anyString(), anyString(), any())).thenReturn("{\"respuesta\":\"ok\"}");
		ia.responderJson("i", "p", ESQUEMA);
		ia.responderJson("i", "p", ESQUEMA);
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.CLOSED);
	}

	@Test
	void siLaPruebaEnHalfOpenFallaVuelveAAbrirse() {
		when(gemini.responderJson(anyString(), anyString(), any()))
			.thenThrow(new ErrorIaException("No se pudo conectar con el servicio de IA"));
		for (int i = 0; i < 4; i++) {
			assertThatThrownBy(() -> ia.responderJson("i", "p", ESQUEMA)).isInstanceOf(ErrorIaException.class);
		}
		await().atMost(Duration.ofSeconds(5))
			.until(() -> circuito.getState() == CircuitBreaker.State.HALF_OPEN);

		assertThatThrownBy(() -> ia.responderJson("i", "p", ESQUEMA)).isInstanceOf(ErrorIaException.class);
		assertThatThrownBy(() -> ia.responderJson("i", "p", ESQUEMA)).isInstanceOf(ErrorIaException.class);
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.OPEN);
	}

	@Test
	void elBulkheadLimitaLasConsultasSimultaneasYProtegeAlRestoDelSistema() throws Exception {
		int maximo = compartimentos.bulkhead(ProveedorIAResiliente.GEMINI).getBulkheadConfig().getMaxConcurrentCalls();
		CountDownLatch colgado = new CountDownLatch(1);
		CountDownLatch dentro = new CountDownLatch(maximo);
		when(gemini.extraerJson(any(), anyString(), anyString(), any())).thenAnswer(inv -> {
			dentro.countDown();
			colgado.await(10, TimeUnit.SECONDS); // Gemini colgado
			return "{}";
		});
		ExecutorService hilos = Executors.newFixedThreadPool(maximo);
		try {
			List<Future<String>> enCurso = new ArrayList<>();
			for (int i = 0; i < maximo; i++) {
				enCurso.add(hilos.submit(() -> ia.extraerJson(new byte[1], "application/pdf", "i", ESQUEMA)));
			}
			assertThat(dentro.await(5, TimeUnit.SECONDS)).isTrue();

			// Los 4 lugares están ocupados: la siguiente consulta se rechaza (tras maxWaitDuration) sin colgarse
			long inicio = System.nanoTime();
			assertThatThrownBy(() -> ia.extraerJson(new byte[1], "application/pdf", "i", ESQUEMA))
				.isInstanceOf(IaOcupadaException.class);
			assertThat(Duration.ofNanos(System.nanoTime() - inicio)).isLessThan(Duration.ofSeconds(3));

			colgado.countDown();
			for (Future<String> f : enCurso) {
				assertThat(f.get(5, TimeUnit.SECONDS)).isEqualTo("{}");
			}
		}
		finally {
			hilos.shutdownNow();
		}
		// Los rechazos del Bulkhead no son fallas de Gemini: el circuito sigue cerrado
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.CLOSED);
	}

	@Test
	void elRateLimiterRechazaElExcesoDeConsultasPorPeriodo() {
		when(gemini.responderJson(anyString(), anyString(), any())).thenReturn("{\"respuesta\":\"ok\"}");
		RateLimiter limite = limites.rateLimiter(ProveedorIAResiliente.GEMINI);
		int permitidas = limite.getRateLimiterConfig().getLimitForPeriod();
		esperarPermisosRenovados();

		int aceptadas = 0;
		int rechazadas = 0;
		for (int i = 0; i < permitidas + 5; i++) {
			try {
				ia.responderJson("i", "p", ESQUEMA);
				aceptadas++;
			}
			catch (LimiteIaException e) {
				assertThat(e).isNotInstanceOfAny(IaSuspendidaException.class, IaOcupadaException.class);
				assertThat(e.getMessage()).contains("límite de consultas");
				rechazadas++;
			}
		}
		assertThat(aceptadas).isEqualTo(permitidas);
		assertThat(rechazadas).isEqualTo(5);
		verify(gemini, times(permitidas)).responderJson(anyString(), anyString(), any());
		// Los rechazos del Rate Limiter no abren el circuito
		assertThat(circuito.getState()).isEqualTo(CircuitBreaker.State.CLOSED);
		esperarPermisosRenovados();
	}

	/** Espera a que el Rate Limiter renueve sus permisos (2 s en la prueba), para que cada prueba empiece limpia. */
	private void esperarPermisosRenovados() {
		RateLimiter limite = limites.rateLimiter(ProveedorIAResiliente.GEMINI);
		await().atMost(Duration.ofSeconds(5))
			.until(() -> limite.getMetrics().getAvailablePermissions() == limite.getRateLimiterConfig()
				.getLimitForPeriod());
	}

}
