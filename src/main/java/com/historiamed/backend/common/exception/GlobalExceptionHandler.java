package com.historiamed.backend.common.exception;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.data.core.PropertyReferenceException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;

import com.historiamed.backend.auth.CaptchaRequeridoException;
import com.historiamed.backend.auth.CredencialesInvalidasException;
import com.historiamed.backend.common.dto.ErrorResponse;
import com.historiamed.backend.ia.ErrorIaException;
import com.historiamed.backend.ia.IaOcupadaException;
import com.historiamed.backend.ia.IaSuspendidaException;
import com.historiamed.backend.ia.LimiteIaException;

import jakarta.servlet.http.HttpServletRequest;

/**
 * Traduce las excepciones a respuestas JSON con el formato {@link ErrorResponse}.
 */
@RestControllerAdvice
public class GlobalExceptionHandler {

	private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);

	@ExceptionHandler(RecursoNoEncontradoException.class)
	ResponseEntity<ErrorResponse> noEncontrado(RecursoNoEncontradoException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.NOT_FOUND, "NO_ENCONTRADO", ex.getMessage(), req);
	}

	@ExceptionHandler(ReglaNegocioException.class)
	ResponseEntity<ErrorResponse> reglaNegocio(ReglaNegocioException ex, HttpServletRequest req) {
		return ResponseEntity.status(HttpStatus.CONFLICT)
			.body(new ErrorResponse(Instant.now(), HttpStatus.CONFLICT.value(), ex.getCodigo(), ex.getMessage(),
					req.getRequestURI(), ex.getDetalles()));
	}

	@ExceptionHandler(AccesoProhibidoException.class)
	ResponseEntity<ErrorResponse> accesoProhibido(AccesoProhibidoException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.FORBIDDEN, "ACCESO_DENEGADO", ex.getMessage(), req);
	}

	@ExceptionHandler(CaptchaRequeridoException.class)
	ResponseEntity<ErrorResponse> captcha(CaptchaRequeridoException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.UNAUTHORIZED, "CAPTCHA_REQUERIDO", ex.getMessage(), req);
	}

	@ExceptionHandler(CredencialesInvalidasException.class)
	ResponseEntity<ErrorResponse> credenciales(CredencialesInvalidasException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.UNAUTHORIZED, "NO_AUTENTICADO", ex.getMessage(), req);
	}

	@ExceptionHandler(AccessDeniedException.class)
	ResponseEntity<ErrorResponse> accesoDenegado(AccessDeniedException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.FORBIDDEN, "ACCESO_DENEGADO", "No tiene permisos para esta operación", req);
	}

	/** La IA no está configurada, superó el límite gratuito o no respondió: el resto del sistema sigue funcionando. */
	@ExceptionHandler(ErrorIaException.class)
	ResponseEntity<ErrorResponse> errorIa(ErrorIaException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.SERVICE_UNAVAILABLE, "IA_NO_DISPONIBLE", ex.getMessage(), req);
	}

	/** Rate Limiter o límite gratuito de Gemini: demasiadas consultas a la IA en poco tiempo. */
	@ExceptionHandler(LimiteIaException.class)
	ResponseEntity<ErrorResponse> limiteIa(LimiteIaException ex, HttpServletRequest req) {
		return conEspera(HttpStatus.TOO_MANY_REQUESTS, "IA_LIMITE", ex, req, 30);
	}

	/** Bulkhead lleno: ya hay el máximo de consultas a la IA en curso. */
	@ExceptionHandler(IaOcupadaException.class)
	ResponseEntity<ErrorResponse> iaOcupada(IaOcupadaException ex, HttpServletRequest req) {
		return conEspera(HttpStatus.SERVICE_UNAVAILABLE, "IA_OCUPADA", ex, req, 5);
	}

	/** Circuit Breaker abierto: la IA está fallando y se dejó de llamarla por unos segundos (fallback). */
	@ExceptionHandler(IaSuspendidaException.class)
	ResponseEntity<ErrorResponse> iaSuspendida(IaSuspendidaException ex, HttpServletRequest req) {
		return conEspera(HttpStatus.SERVICE_UNAVAILABLE, "IA_SUSPENDIDA", ex, req, 30);
	}

	/** Respuesta de error con la cabecera Retry-After: cuántos segundos conviene esperar antes de reintentar. */
	private static ResponseEntity<ErrorResponse> conEspera(HttpStatus status, String error, RuntimeException ex,
			HttpServletRequest req, int segundos) {
		return ResponseEntity.status(status)
			.header("Retry-After", String.valueOf(segundos))
			.body(ErrorResponse.de(status.value(), error, ex.getMessage(), req.getRequestURI()));
	}

	@ExceptionHandler(MethodArgumentNotValidException.class)
	ResponseEntity<ErrorResponse> validacion(MethodArgumentNotValidException ex, HttpServletRequest req) {
		Map<String, String> errores = new LinkedHashMap<>();
		ex.getBindingResult().getFieldErrors().forEach(e -> errores.putIfAbsent(e.getField(), e.getDefaultMessage()));
		ErrorResponse body = new ErrorResponse(Instant.now(), 400, "VALIDACION", "Hay datos inválidos",
				req.getRequestURI(), errores);
		return ResponseEntity.badRequest().body(body);
	}

	@ExceptionHandler({ HttpMessageNotReadableException.class, MethodArgumentTypeMismatchException.class,
			PropertyReferenceException.class })
	ResponseEntity<ErrorResponse> peticionInvalida(Exception ex, HttpServletRequest req) {
		return respuesta(HttpStatus.BAD_REQUEST, "PETICION_INVALIDA", "La petición tiene un formato inválido", req);
	}

	@ExceptionHandler(MaxUploadSizeExceededException.class)
	ResponseEntity<ErrorResponse> archivoMuyGrande(MaxUploadSizeExceededException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.CONTENT_TOO_LARGE, "ARCHIVO_MUY_GRANDE", "El archivo supera el máximo de 10 MB",
				req);
	}

	@ExceptionHandler(MissingServletRequestPartException.class)
	ResponseEntity<ErrorResponse> archivoFaltante(MissingServletRequestPartException ex, HttpServletRequest req) {
		return respuesta(HttpStatus.BAD_REQUEST, "PETICION_INVALIDA", "Adjunte el archivo", req);
	}

	/** Respaldo para duplicados que llegan a la BD (por ejemplo, dos altas simultáneas con el mismo DNI). */
	@ExceptionHandler(DataIntegrityViolationException.class)
	ResponseEntity<ErrorResponse> integridad(DataIntegrityViolationException ex, HttpServletRequest req) {
		log.warn("Violación de integridad en {}: {}", req.getRequestURI(), ex.getMostSpecificCause().getMessage());
		return respuesta(HttpStatus.CONFLICT, "CONFLICTO", "Los datos entran en conflicto con un registro existente",
				req);
	}

	@ExceptionHandler(Exception.class)
	ResponseEntity<ErrorResponse> general(Exception ex, HttpServletRequest req) {
		// Excepciones propias de Spring MVC (404 de ruta, 405, 415...) conservan su código HTTP
		if (ex instanceof org.springframework.web.ErrorResponse springError) {
			HttpStatus status = HttpStatus.valueOf(springError.getStatusCode().value());
			return respuesta(status, status.name(), status.getReasonPhrase(), req);
		}
		log.error("Error no controlado en {}", req.getRequestURI(), ex);
		return respuesta(HttpStatus.INTERNAL_SERVER_ERROR, "ERROR_INTERNO", "Ocurrió un error inesperado", req);
	}

	private static ResponseEntity<ErrorResponse> respuesta(HttpStatus status, String error, String mensaje,
			HttpServletRequest req) {
		return ResponseEntity.status(status).body(ErrorResponse.de(status.value(), error, mensaje, req.getRequestURI()));
	}

}
