package io.gavio.interceptors.pii;

import io.gavio.types.PdfInput;

/** Detects PII in a PDF and returns per-page coordinates for any detected text. */
public interface PdfModalityScanner {

    String name();

    ModalityScanResult scanPdf(PdfInput pdf);
}
