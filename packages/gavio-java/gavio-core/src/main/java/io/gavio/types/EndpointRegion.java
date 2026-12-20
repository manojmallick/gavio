package io.gavio.types;

import io.gavio.GavioException.ConfigurationException;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/** A provider endpoint's concrete region and declared residency jurisdiction. */
public record EndpointRegion(String id, String jurisdiction) {

    public EndpointRegion {
        if (id == null || jurisdiction == null || id.isBlank() || jurisdiction.isBlank()) {
            throw new ConfigurationException("endpoint region id and jurisdiction must be non-empty");
        }
        id = id.trim().toLowerCase(Locale.ROOT);
        jurisdiction = jurisdiction.trim().toLowerCase(Locale.ROOT);
    }

    public Map<String, String> toMap() {
        Map<String, String> out = new LinkedHashMap<>();
        out.put("id", id);
        out.put("jurisdiction", jurisdiction);
        return out;
    }
}
