package io.gavio.types;

import io.gavio.GavioException.ConfigurationException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.TreeSet;

/** Request-level residency selector: the EU jurisdiction or explicit endpoint region ids. */
public record ResidencyRequirement(String jurisdiction, List<String> regions) {

    public ResidencyRequirement {
        regions = regions == null ? List.of() : normalizeRegions(regions);
        if (jurisdiction != null) {
            jurisdiction = normalize(jurisdiction);
            if (!"eu".equals(jurisdiction) || !regions.isEmpty()) {
                throw new ConfigurationException("residency jurisdiction must be 'eu' and cannot include region ids");
            }
        } else if (regions.isEmpty()) {
            throw new ConfigurationException("residency region list must contain a non-empty region id");
        }
    }

    public static ResidencyRequirement eu() {
        return new ResidencyRequirement("eu", List.of());
    }

    public static ResidencyRequirement regions(List<String> regions) {
        return new ResidencyRequirement(null, regions);
    }

    public static ResidencyRequirement region(String region) {
        return regions(List.of(region));
    }

    /** Parse the request wire shape: {@code "eu"} or a list of region identifiers. */
    public static ResidencyRequirement parse(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof ResidencyRequirement requirement) {
            return requirement;
        }
        if (value instanceof String text) {
            if ("eu".equals(normalize(text))) {
                return eu();
            }
            throw new ConfigurationException("residency string must be 'eu'; use a region list otherwise");
        }
        if (value instanceof List<?> items) {
            List<String> strings = new ArrayList<>();
            for (Object item : items) {
                if (!(item instanceof String text) || text.isBlank()) {
                    throw new ConfigurationException("residency region list must contain non-empty strings");
                }
                strings.add(text);
            }
            return regions(strings);
        }
        throw new ConfigurationException("residency must be 'eu' or a list of region ids");
    }

    public Object toWire() {
        return jurisdiction != null ? jurisdiction : regions;
    }

    public boolean matches(EndpointRegion endpoint) {
        return jurisdiction != null
                ? "eu".equals(endpoint.jurisdiction())
                : regions.contains(endpoint.id()) || regions.contains(endpoint.jurisdiction());
    }

    private static List<String> normalizeRegions(List<String> values) {
        TreeSet<String> normalized = new TreeSet<>();
        for (String value : values) {
            if (value == null || value.isBlank()) {
                throw new ConfigurationException("residency region list must contain non-empty strings");
            }
            if (!normalized.add(normalize(value))) {
                throw new ConfigurationException("residency region list contains duplicate region ids");
            }
        }
        return List.copyOf(normalized);
    }

    private static String normalize(String value) {
        return value.trim().toLowerCase(Locale.ROOT);
    }
}
