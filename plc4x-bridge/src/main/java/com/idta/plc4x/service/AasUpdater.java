package com.idta.plc4x.service;

import com.idta.plc4x.config.BasyxConfig;
import com.idta.plc4x.config.MappingConfig;
import com.idta.plc4x.model.TagMapping;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientResponseException;
import org.springframework.web.util.UriUtils;

import javax.script.ScriptEngine;
import javax.script.ScriptEngineManager;
import javax.script.ScriptException;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.*;

/**
 * Service for updating AAS submodel elements via the submodel repository API
 * of the AAS server (AAS Part 2, version 3), as BaSyx 2 serves it.
 *
 * Pushes PLC values to AAS based on configured mappings.
 *
 * Note: The transformation feature uses JavaScript ScriptEngine which internally
 * uses eval-like execution. This is intentional for user-defined transformations
 * like scaling (value * 0.1) or conditionals. Transformations are configured by
 * trusted administrators, not arbitrary user input.
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AasUpdater {

    private final WebClient basyxWebClient;
    private final BasyxConfig basyxConfig;
    private final MappingConfig mappingConfig;

    // JavaScript engine for transformations - uses admin-configured expressions only
    private final ScriptEngine scriptEngine = new ScriptEngineManager().getEngineByName("javascript");

    /**
     * Update an AAS submodel element with a PLC value.
     *
     * @param mapping Mapping configuration
     * @param value   Raw value from PLC
     * @return true if update successful
     */
    public boolean updateElement(TagMapping mapping, Object value) {
        if (!mapping.isEnabled()) {
            return false;
        }

        // Check if update is needed based on mode
        if (mapping.getUpdateMode() == TagMapping.UpdateMode.ON_CHANGE) {
            if (!mappingConfig.hasValueChanged(mapping.getId(), value)) {
                log.debug("Value unchanged for mapping {}, skipping update", mapping.getId());
                return true;
            }
        }

        // Apply transformation if configured
        Object transformedValue = value;
        if (mapping.getTransformation() != null && !mapping.getTransformation().isBlank()) {
            transformedValue = applyTransformation(value, mapping.getTransformation());
        }

        // Build the API path
        String path = buildElementPath(mapping);

        log.debug("Updating AAS element: {} with value: {}", path, transformedValue);

        try {
            // The value of a Property is sent alone, as a JSON string
            String payload = createValuePayload(transformedValue);

            // Send PATCH request to update the element value
            basyxWebClient.patch()
                    .uri(URI.create(baseUrl() + path + "/$value"))
                    .contentType(MediaType.APPLICATION_JSON)
                    .bodyValue(payload)
                    .retrieve()
                    .toBodilessEntity()
                    .block();

            // Update last known value
            mappingConfig.updateLastValue(mapping.getId(), value);

            log.debug("Successfully updated AAS element: {}", path);
            return true;

        } catch (WebClientResponseException e) {
            log.error("HTTP error updating AAS element {}: {} - {}",
                    path, e.getStatusCode(), e.getResponseBodyAsString());
            return false;
        } catch (Exception e) {
            log.error("Error updating AAS element {}: {}", path, e.getMessage());
            return false;
        }
    }

    /**
     * Update multiple AAS elements in batch.
     *
     * @param updates Map of mapping to value
     * @return Map of mapping ID to success status
     */
    public Map<String, Boolean> updateElements(Map<TagMapping, Object> updates) {
        Map<String, Boolean> results = new HashMap<>();

        for (Map.Entry<TagMapping, Object> entry : updates.entrySet()) {
            TagMapping mapping = entry.getKey();
            Object value = entry.getValue();
            boolean success = updateElement(mapping, value);
            results.put(mapping.getId(), success);
        }

        return results;
    }

    /**
     * Read current value from AAS element.
     *
     * @param mapping Mapping configuration
     * @return Current value or null
     */
    public Object readElementValue(TagMapping mapping) {
        String path = buildElementPath(mapping);

        try {
            return basyxWebClient.get()
                    .uri(URI.create(baseUrl() + path + "/$value"))
                    .retrieve()
                    .bodyToMono(Object.class)
                    .block();
        } catch (Exception e) {
            log.error("Error reading AAS element {}: {}", path, e.getMessage());
            return null;
        }
    }

    /**
     * Check if AAS element exists.
     *
     * @param mapping Mapping configuration
     * @return true if element exists
     */
    public boolean elementExists(TagMapping mapping) {
        String path = buildElementPath(mapping);

        try {
            basyxWebClient.get()
                    .uri(URI.create(baseUrl() + path))
                    .retrieve()
                    .toBodilessEntity()
                    .block();
            return true;
        } catch (WebClientResponseException.NotFound e) {
            return false;
        } catch (Exception e) {
            log.error("Error checking AAS element existence {}: {}", path, e.getMessage());
            return false;
        }
    }

    /**
     * Validate all mappings for a connection.
     *
     * @param connectionId Connection identifier
     * @return Map of mapping ID to validation result
     */
    public Map<String, String> validateMappings(String connectionId) {
        Map<String, String> results = new HashMap<>();

        for (TagMapping mapping : mappingConfig.getMappings(connectionId)) {
            try {
                if (elementExists(mapping)) {
                    results.put(mapping.getId(), "OK");
                } else {
                    results.put(mapping.getId(), "Element not found");
                }
            } catch (Exception e) {
                results.put(mapping.getId(), "Error: " + e.getMessage());
            }
        }

        return results;
    }

    /**
     * Base URL of the AAS server, without a trailing slash.
     */
    private String baseUrl() {
        String url = basyxConfig.getAasServer().getUrl();
        return url.endsWith("/") ? url.substring(0, url.length() - 1) : url;
    }

    /**
     * Build the API path for a submodel element from the configured endpoint
     * template. The mapping holds the plain identifiers; the API expects them
     * Base64URL-encoded.
     */
    private String buildElementPath(TagMapping mapping) {
        String endpoint = basyxConfig.getSubmodelEndpoint()
                .replace("{shellId}", encodeId(mapping.getShellId()))
                .replace("{submodelId}", encodeId(mapping.getSubmodelId()));
        if (endpoint.endsWith("/")) {
            endpoint = endpoint.substring(0, endpoint.length() - 1);
        }

        // idShort path: "Motor/Speed" becomes "Motor.Speed"
        StringBuilder elementPath = new StringBuilder();
        for (String idShort : mapping.getElementPath().split("[/.]")) {
            if (idShort.isEmpty()) {
                continue;
            }
            if (elementPath.length() > 0) {
                elementPath.append('.');
            }
            elementPath.append(UriUtils.encodePathSegment(idShort, StandardCharsets.UTF_8));
        }

        return endpoint + "/" + elementPath;
    }

    /**
     * Base64URL-encode an identifier for use in a path.
     */
    private String encodeId(String id) {
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(id.getBytes(StandardCharsets.UTF_8));
    }

    /**
     * Create the value-only payload of a Property: the value as a JSON string.
     * BaSyx 2 answers 500 to a JSON number and to an object.
     */
    private String createValuePayload(Object value) {
        String text = value != null ? value.toString() : "";
        StringBuilder json = new StringBuilder(text.length() + 2).append('"');
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            switch (c) {
                case '"' -> json.append("\\\"");
                case '\\' -> json.append("\\\\");
                case '\n' -> json.append("\\n");
                case '\r' -> json.append("\\r");
                case '\t' -> json.append("\\t");
                default -> {
                    if (c < 0x20) {
                        json.append(String.format("\\u%04x", (int) c));
                    } else {
                        json.append(c);
                    }
                }
            }
        }
        return json.append('"').toString();
    }

    /**
     * Apply transformation expression to value.
     *
     * This uses JavaScript ScriptEngine to execute admin-configured transformation
     * expressions like "value * 0.1" or "value > 100 ? 'HIGH' : 'NORMAL'".
     * Transformations are configured via the mapping API by trusted administrators.
     *
     * @param value      Raw value
     * @param expression JavaScript expression (uses 'value' variable)
     * @return Transformed value
     */
    private Object applyTransformation(Object value, String expression) {
        if (scriptEngine == null) {
            log.warn("JavaScript engine not available, skipping transformation");
            return value;
        }

        try {
            scriptEngine.put("value", value);
            // ScriptEngine.eval executes the configured transformation expression
            Object result = scriptEngine.eval(expression);
            log.debug("Transformation '{}' applied: {} -> {}", expression, value, result);
            return result;
        } catch (ScriptException e) {
            log.error("Error applying transformation '{}' to value {}: {}",
                    expression, value, e.getMessage());
            return value;
        }
    }
}
