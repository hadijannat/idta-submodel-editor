package com.idta.plc4x;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;

import static org.hamcrest.Matchers.hasItem;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
class PlcBridgeApplicationTests {

    @Test
    void publishesConnectionAndReadContracts(@Autowired WebApplicationContext context) throws Exception {
        // Springdoc generates this document on demand, after the context has started.
        MockMvcBuilders.webAppContextSetup(context).build()
                .perform(get("/api-docs"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.paths['/api/plc/connect'].post.requestBody.content"
                        + "['application/json'].schema['$ref']")
                        .value("#/components/schemas/PlcConnectionRequest"))
                .andExpect(jsonPath("$.components.schemas.PlcConnectionRequest.required",
                        hasItem("connectionString")))
                .andExpect(jsonPath("$.paths['/api/plc/tags/read'].post.operationId").value("readTags"))
                .andExpect(jsonPath("$.paths['/api/plc/connections/{connectionId}'].delete").exists());
    }
}
