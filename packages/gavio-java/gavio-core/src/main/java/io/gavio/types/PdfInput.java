package io.gavio.types;

/** Opaque PDF bytes attached to a request for a provider adapter that supports them. */
public record PdfInput(byte[] content) {
    public PdfInput {
        content = content == null ? new byte[0] : content.clone();
    }

    @Override
    public byte[] content() {
        return content.clone();
    }
}
