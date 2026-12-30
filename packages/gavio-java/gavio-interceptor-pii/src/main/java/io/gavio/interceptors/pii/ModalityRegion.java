package io.gavio.interceptors.pii;

/** Normalized PII box; page indexes are zero-based and coordinates are in [0, 1]. */
public record ModalityRegion(
        int pageIndex,
        double x,
        double y,
        double width,
        double height,
        String entityType,
        Integer textStart,
        Integer textEnd) {

    /** A region without an OCR text span or an already classified entity. */
    public ModalityRegion(int pageIndex, double x, double y, double width, double height) {
        this(pageIndex, x, y, width, height, null, null, null);
    }
}
