package io.gavio.interceptors.pii;

import io.gavio.GavioException;

/** A multimodal request could not be scanned or safely masked before dispatch. */
public final class ModalitySecurityException extends GavioException {

    public ModalitySecurityException(String message) {
        super(message);
    }

    public ModalitySecurityException(String message, Throwable cause) {
        super(message, cause);
    }
}
