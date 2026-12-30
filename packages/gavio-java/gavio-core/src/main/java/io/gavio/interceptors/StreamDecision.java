package io.gavio.interceptors;

import java.util.Objects;

/** Approved text from one streaming post-interceptor invocation. */
public record StreamDecision(String text, boolean stop, Throwable error) {

    public StreamDecision {
        Objects.requireNonNull(text, "text");
        if (stop && error == null) {
            throw new IllegalArgumentException("a stop decision must include an error");
        }
    }

    public static StreamDecision pass(String text) {
        return new StreamDecision(text, false, null);
    }

    public static StreamDecision stop(String safeText, Throwable error) {
        return new StreamDecision(safeText, true, Objects.requireNonNull(error, "error"));
    }
}
