package com.historiamed.backend.ia;

/**
 * Circuit Breaker abierto: la IA falló muchas veces seguidas y se dejó de llamarla por un tiempo (fallback). El
 * usuario recibe la respuesta al instante en lugar de esperar a un servicio caído, y puede seguir llenando a mano.
 */
public class IaSuspendidaException extends LimiteIaException {

	public IaSuspendidaException(String mensaje) {
		super(mensaje);
	}

}
