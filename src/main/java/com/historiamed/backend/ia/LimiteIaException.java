package com.historiamed.backend.ia;

/**
 * La consulta a la IA no se hizo por exceso de uso: la capa gratuita de Gemini la rechazó (429) o se superó el
 * límite propio de consultas por minuto (Rate Limiter). Conviene esperar y repetirla.
 */
public class LimiteIaException extends ErrorIaException {

	public LimiteIaException(String mensaje) {
		super(mensaje);
	}

}
