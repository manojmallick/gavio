package io.gavio.interceptors.pii;

import io.gavio.types.PdfInput;
import java.util.List;

/** Applies opaque redactions to PDF bytes using normalized page-relative regions. */
public interface PdfMasker {

    byte[] mask(PdfInput pdf, List<ModalityRegion> regions);
}
