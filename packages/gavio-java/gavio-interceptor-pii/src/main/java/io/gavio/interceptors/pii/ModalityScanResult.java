package io.gavio.interceptors.pii;

import java.util.List;

/**
 * Result of an image or PDF modality scanner (F-SEC-09/F-SEC-11).
 *
 * @param text OCR-extracted text (empty when none); fed to the text PII scanners
 * @param entityTypes direct detections; mask mode requires one entry per occurrence
 * @param regions normalized boxes; OCR text spans map text-scanner matches to page regions
 */
public record ModalityScanResult(String text, List<String> entityTypes, List<ModalityRegion> regions) {
    public ModalityScanResult {
        text = text == null ? "" : text;
        entityTypes = entityTypes == null ? List.of() : List.copyOf(entityTypes);
        regions = regions == null ? List.of() : List.copyOf(regions);
    }

    /** Constructor retained for F-SEC-09 scanner implementations. */
    public ModalityScanResult(String text, List<String> entityTypes) {
        this(text, entityTypes, List.of());
    }
}
