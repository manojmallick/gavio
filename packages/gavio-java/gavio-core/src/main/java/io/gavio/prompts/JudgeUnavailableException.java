package io.gavio.prompts;

/** Raised by a judge adapter when its backend cannot provide a judgment. */
public class JudgeUnavailableException extends RuntimeException {

    public JudgeUnavailableException(String message) {
        super(message);
    }

    public JudgeUnavailableException(String message, Throwable cause) {
        super(message, cause);
    }
}
