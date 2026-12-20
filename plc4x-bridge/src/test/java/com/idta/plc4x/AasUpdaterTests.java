package com.idta.plc4x;

import com.idta.plc4x.config.BasyxConfig;
import com.idta.plc4x.config.MappingConfig;
import com.idta.plc4x.model.TagMapping;
import com.idta.plc4x.service.AasUpdater;
import tools.jackson.databind.json.JsonMapper;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Checks the requests the bridge sends to the AAS server.
 *
 * The local server answers as the BaSyx 2 submodel repository does: 204 for a
 * value sent as a JSON string to an element it knows, 404 for another path.
 */
class AasUpdaterTests {

    private static final String SUBMODEL_ID = "urn:demo:sm:production-data";
    private static final String ENCODED_SUBMODEL_ID = Base64.getUrlEncoder().withoutPadding()
            .encodeToString(SUBMODEL_ID.getBytes(StandardCharsets.UTF_8));
    private static final String KNOWN_ELEMENTS = "/submodels/" + ENCODED_SUBMODEL_ID + "/submodel-elements/";

    private record Received(String method, String path, String contentType, String body) {
    }

    private final List<Received> requests = new ArrayList<>();
    private HttpServer server;
    private AasUpdater updater;

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            String path = exchange.getRequestURI().getRawPath();
            synchronized (requests) {
                requests.add(new Received(exchange.getRequestMethod(), path,
                        exchange.getRequestHeaders().getFirst("Content-Type"), body));
            }
            boolean known = path.startsWith(KNOWN_ELEMENTS);
            boolean jsonString = body.isEmpty() || (body.startsWith("\"") && body.endsWith("\""));
            int status = !known ? 404 : jsonString ? 204 : 500;
            exchange.sendResponseHeaders(status, -1);
            exchange.close();
        });
        server.start();

        BasyxConfig basyxConfig = new BasyxConfig();
        basyxConfig.getAasServer().setUrl("http://127.0.0.1:" + server.getAddress().getPort());
        updater = new AasUpdater(basyxConfig.basyxWebClient(), basyxConfig, new MappingConfig(), new JsonMapper());
    }

    @AfterEach
    void stopServer() {
        server.stop(0);
    }

    private TagMapping mapping(String elementPath) {
        TagMapping mapping = new TagMapping();
        mapping.setId("mapping-1");
        mapping.setPlcTag("RANDOM/temperature:REAL");
        mapping.setShellId("urn:demo:aas:pump-001");
        mapping.setSubmodelId(SUBMODEL_ID);
        mapping.setElementPath(elementPath);
        mapping.setUpdateMode(TagMapping.UpdateMode.IMMEDIATE);
        return mapping;
    }

    @Test
    void writesTheValueAsJsonStringToTheSubmodelRepository() {
        assertTrue(updater.updateElement(mapping("Temperature"), 22.5));

        assertEquals(1, requests.size());
        Received request = requests.get(0);
        assertEquals("PATCH", request.method());
        assertEquals(KNOWN_ELEMENTS + "Temperature/$value", request.path());
        assertEquals("application/json", request.contentType());
        assertEquals("\"22.5\"", request.body());
    }

    @Test
    void writesANestedElementWithADottedPath() {
        assertTrue(updater.updateElement(mapping("Motor/Speed"), 100));

        assertEquals(KNOWN_ELEMENTS + "Motor.Speed/$value", requests.get(0).path());
        assertEquals("\"100\"", requests.get(0).body());
    }

    @Test
    void writesBooleanAndTextValuesAsJsonStrings() {
        assertTrue(updater.updateElement(mapping("Running"), true));
        assertTrue(updater.updateElement(mapping("State"), "say \"on\"\\now\n"));

        assertEquals("\"true\"", requests.get(0).body());
        assertEquals("\"say \\\"on\\\"\\\\now\\n\"", requests.get(1).body());
    }

    @Test
    void preservesUnicodeAndControlCharactersInOneJsonString() {
        String value = "Temperature 21 °C\t📟\r\n\b\f";
        assertTrue(updater.updateElement(mapping("State"), value));
        assertEquals(value, new JsonMapper().readValue(requests.get(0).body(), String.class));
    }

    @Test
    void reportsAFailedWrite() {
        TagMapping unknown = mapping("Temperature");
        unknown.setSubmodelId("urn:demo:sm:unknown");

        assertFalse(updater.updateElement(unknown, 22.5));
    }

    @Test
    void checksAnElementAtTheSameAddress() {
        assertTrue(updater.elementExists(mapping("Temperature")));

        assertEquals("GET", requests.get(0).method());
        assertEquals(KNOWN_ELEMENTS + "Temperature", requests.get(0).path());
    }

    @Test
    void usesTheConfiguredEndpointTemplate() {
        BasyxConfig basyxConfig = new BasyxConfig();
        basyxConfig.getAasServer().setUrl("http://127.0.0.1:" + server.getAddress().getPort());
        basyxConfig.setSubmodelEndpoint("/shells/{shellId}/submodels/{submodelId}/submodel-elements");
        AasUpdater custom = new AasUpdater(basyxConfig.basyxWebClient(), basyxConfig, new MappingConfig(), new JsonMapper());

        custom.updateElement(mapping("Temperature"), 22.5);

        String encodedShellId = Base64.getUrlEncoder().withoutPadding()
                .encodeToString("urn:demo:aas:pump-001".getBytes(StandardCharsets.UTF_8));
        assertEquals("/shells/" + encodedShellId + "/submodels/" + ENCODED_SUBMODEL_ID
                + "/submodel-elements/Temperature/$value", requests.get(0).path());
    }
}
