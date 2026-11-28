package com.historiamed.backend.ia;

/**
 * Bulkhead lleno: ya hay el máximo de consultas a la IA en curso. Se rechaza al momento para que la IA no ocupe
 * todos los hilos del servidor y el resto del sistema (pacientes, citas, atención) siga respondiendo.
 */
public class IaOcupadaException extends LimiteIaException {

	public IaOcupadaException(String mensaje) {
		super(mensaje);
	}

}
