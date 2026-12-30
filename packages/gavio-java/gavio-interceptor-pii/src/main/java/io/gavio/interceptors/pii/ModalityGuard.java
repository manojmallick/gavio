package io.gavio.interceptors.pii;

import io.gavio.GavioException.PiiBlockedException;
import io.gavio.GavioRequest;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.pii.scanners.DefaultScanners;
import io.gavio.types.PdfInput;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;

/** Scan image and PDF inputs before provider dispatch (F-SEC-09/F-SEC-11). */
public final class ModalityGuard implements Interceptor {

    private final List<ModalityScanner> scanners;
    private final List<PdfModalityScanner> pdfScanners;
    private final List<PiiScanner> textScanners;
    private final String onDetect;
    private final PdfMasker pdfMasker;

    public ModalityGuard(List<ModalityScanner> scanners) {
        this(scanners, List.of(), null, "tag", null);
    }

    public ModalityGuard(List<ModalityScanner> scanners, List<PiiScanner> textScanners, String onDetect) {
        this(scanners, List.of(), textScanners, onDetect, null);
    }

    /** Full image/PDF configuration. A masker is mandatory when {@code onDetect="mask"}. */
    public ModalityGuard(
            List<ModalityScanner> scanners,
            List<PdfModalityScanner> pdfScanners,
            List<PiiScanner> textScanners,
            String onDetect,
            PdfMasker pdfMasker) {
        if (!onDetect.equals("tag") && !onDetect.equals("block") && !onDetect.equals("mask")) {
            throw new IllegalArgumentException("onDetect must be 'tag', 'block', or 'mask'");
        }
        if (onDetect.equals("mask") && pdfMasker == null) {
            throw new ModalitySecurityException("onDetect='mask' requires a PDF masker");
        }
        this.scanners = scanners == null ? List.of() : List.copyOf(scanners);
        this.pdfScanners = pdfScanners == null ? List.of() : List.copyOf(pdfScanners);
        this.textScanners = textScanners != null ? List.copyOf(textScanners) : DefaultScanners.defaults();
        this.onDetect = onDetect;
        this.pdfMasker = pdfMasker;
    }

    @Override
    public String name() {
        return "modality_guard";
    }

    @Override
    public CompletableFuture<GavioRequest> before(GavioRequest request, InterceptorContext ctx) {
        if (request.images().isEmpty() && request.pdfs().isEmpty()) {
            return CompletableFuture.completedFuture(request);
        }
        try {
            Set<String> found = new TreeSet<>();
            Set<String> imageFound = new TreeSet<>();
            List<Set<String>> pdfFound = new ArrayList<>();
            List<List<ModalityRegion>> pdfRegions = new ArrayList<>();

            for (byte[] image : request.images()) {
                for (ModalityScanner scanner : scanners) {
                    Analysis analysis = analyze(scanner.scan(image));
                    found.addAll(analysis.types());
                    imageFound.addAll(analysis.types());
                }
            }

            if (!request.pdfs().isEmpty() && pdfScanners.isEmpty()) {
                throw new ModalitySecurityException("PDF input cannot be scanned: no PDF scanner is configured");
            }

            for (PdfInput pdf : request.pdfs()) {
                Set<String> types = new TreeSet<>();
                List<ModalityRegion> regions = new ArrayList<>();
                for (PdfModalityScanner scanner : pdfScanners) {
                    ModalityScanResult result = scanner.scanPdf(pdf);
                    if (onDetect.equals("mask")) validateRegions(result);
                    Analysis analysis = analyze(result);
                    if (onDetect.equals("mask") && !analysis.uncovered().isEmpty()) {
                        throw new ModalitySecurityException(
                                "PII detections lack complete mask regions for: "
                                        + String.join(", ", new TreeSet<>(analysis.uncovered())));
                    }
                    found.addAll(analysis.types());
                    types.addAll(analysis.types());
                    regions.addAll(analysis.regions());
                }
                pdfFound.add(types);
                pdfRegions.add(deduplicateRegions(regions));
            }

            if (!found.isEmpty()) {
                ctx.recordPii(new ArrayList<>(found));
            }
            if (onDetect.equals("block") && !found.isEmpty()) {
                return CompletableFuture.failedFuture(new PiiBlockedException(new ArrayList<>(found)));
            }
            if (!onDetect.equals("mask") || found.isEmpty()) {
                return CompletableFuture.completedFuture(request);
            }
            if (!imageFound.isEmpty()) {
                throw new ModalitySecurityException("image PII was detected but this guard has no image masker");
            }

            List<PdfInput> masked = new ArrayList<>(request.pdfs());
            for (int pdfIndex = 0; pdfIndex < pdfFound.size(); pdfIndex++) {
                Set<String> types = pdfFound.get(pdfIndex);
                if (types.isEmpty()) continue;
                List<ModalityRegion> regions = pdfRegions.get(pdfIndex).stream()
                        .filter(region -> region.entityType() != null && types.contains(region.entityType()))
                        .toList();
                Set<String> coveredTypes = new TreeSet<>();
                regions.forEach(region -> coveredTypes.add(region.entityType()));
                Set<String> missing = new TreeSet<>(types);
                missing.removeAll(coveredTypes);
                if (!missing.isEmpty()) {
                    throw new ModalitySecurityException(
                            "PII detections lack valid mask regions for: " + String.join(", ", missing));
                }
                byte[] content = pdfMasker.mask(request.pdfs().get(pdfIndex), regions);
                if (content == null || content.length == 0
                        || Arrays.equals(content, request.pdfs().get(pdfIndex).content())) {
                    throw new ModalitySecurityException("PDF masker returned empty or unchanged bytes");
                }
                masked.set(pdfIndex, new PdfInput(content));
            }
            return CompletableFuture.completedFuture(request.withPdfs(masked));
        } catch (RuntimeException error) {
            return CompletableFuture.failedFuture(error);
        }
    }

    private Analysis analyze(ModalityScanResult result) {
        Set<String> types = new TreeSet<>(result.entityTypes());
        Set<String> uncovered = new TreeSet<>();
        List<ModalityRegion> regions = new ArrayList<>();
        java.util.Map<String, Integer> directCounts = new java.util.HashMap<>();
        java.util.Map<String, Integer> regionCounts = new java.util.HashMap<>();
        for (String entityType : result.entityTypes()) {
            directCounts.merge(entityType.trim(), 1, Integer::sum);
        }
        for (ModalityRegion region : result.regions()) {
            if (region.entityType() != null && !region.entityType().isBlank()) {
                String entityType = region.entityType().trim();
                types.add(entityType);
                regions.add(new ModalityRegion(
                        region.pageIndex(), region.x(), region.y(), region.width(), region.height(),
                        entityType, region.textStart(), region.textEnd()));
                regionCounts.merge(entityType, 1, Integer::sum);
            }
        }
        for (java.util.Map.Entry<String, Integer> entry : directCounts.entrySet()) {
            if (regionCounts.getOrDefault(entry.getKey(), 0) < entry.getValue()) {
                uncovered.add(entry.getKey());
            }
        }
        if (result.text().isEmpty()) return new Analysis(types, regions, uncovered);

        for (PiiScanner scanner : textScanners) {
            List<PiiMatch> matches = scanner.scan(result.text(), new ScanContext());
            if (matches.isEmpty()) continue;
            types.add(scanner.entityType());
            for (PiiMatch match : matches) {
                List<ModalityRegion> matchingRegions = new ArrayList<>();
                for (ModalityRegion region : result.regions()) {
                    if (region.textStart() != null && region.textEnd() != null
                            && region.textStart() < match.end() && region.textEnd() > match.start()) {
                        matchingRegions.add(region);
                        regions.add(new ModalityRegion(
                                region.pageIndex(), region.x(), region.y(), region.width(), region.height(),
                                scanner.entityType(), region.textStart(), region.textEnd()));
                    }
                }
                if (!hasCompleteTextCoverage(result.text(), match, matchingRegions)) {
                    uncovered.add(scanner.entityType());
                }
            }
        }
        return new Analysis(types, regions, uncovered);
    }

    private static boolean hasCompleteTextCoverage(
            String text, PiiMatch match, List<ModalityRegion> regions) {
        for (int offset = match.start(); offset < match.end(); offset++) {
            char character = text.charAt(offset);
            if (Character.isWhitespace(character) || Character.isSpaceChar(character)) continue;
            boolean covered = false;
            for (ModalityRegion region : regions) {
                if (region.textStart() != null && region.textEnd() != null
                        && region.textStart() <= offset && region.textEnd() > offset) {
                    covered = true;
                    break;
                }
            }
            if (!covered) return false;
        }
        return true;
    }

    private static void validateRegions(ModalityScanResult result) {
        if (result.entityTypes().stream().anyMatch(type -> type == null || type.isBlank())) {
            throw new ModalitySecurityException("PDF scanner returned an invalid direct entity type");
        }
        for (ModalityRegion region : result.regions()) {
            if (region.pageIndex() < 0
                    || !Double.isFinite(region.x()) || !Double.isFinite(region.y())
                    || !Double.isFinite(region.width()) || !Double.isFinite(region.height())
                    || region.x() < 0 || region.y() < 0 || region.width() <= 0 || region.height() <= 0
                    || region.x() + region.width() > 1 || region.y() + region.height() > 1
                    || (region.textStart() == null) != (region.textEnd() == null)
                    || (region.textStart() != null && (region.textStart() < 0
                            || region.textEnd() <= region.textStart() || region.textEnd() > result.text().length()))
                    || (region.entityType() != null && region.entityType().isBlank())) {
                throw new ModalitySecurityException("PDF scanner returned an invalid normalized region");
            }
        }
    }

    private static List<ModalityRegion> deduplicateRegions(List<ModalityRegion> regions) {
        return List.copyOf(new LinkedHashSet<>(regions));
    }

    private record Analysis(Set<String> types, List<ModalityRegion> regions, Set<String> uncovered) {}
}
