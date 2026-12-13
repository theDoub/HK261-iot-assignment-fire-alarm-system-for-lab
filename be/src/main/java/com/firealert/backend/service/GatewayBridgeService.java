package com.firealert.backend.service;

import java.time.Duration;
import java.util.HashMap;
import java.util.Map;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;

import lombok.extern.slf4j.Slf4j;

/**
 * Bridges the Spring Boot API to the Local IoT Gateway HTTP API (T08).
 */
@Slf4j
@Service
public class GatewayBridgeService {

    private final RestClient restClient;
    private final String gatewayToken;

    public GatewayBridgeService(
            @Value("${app.gateway.base-url:http://127.0.0.1:8000}") String gatewayBaseUrl,
            @Value("${app.gateway.token:}") String gatewayToken
    ) {
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(2));
        factory.setReadTimeout(Duration.ofSeconds(3));

        this.restClient = RestClient.builder()
                .baseUrl(gatewayBaseUrl)
                .requestFactory(factory)
                .build();
        this.gatewayToken = gatewayToken == null ? "" : gatewayToken.trim();
    }

    public Map<String, Object> getLiveState() {
        try {
            Map<String, Object> state = restClient.get()
                    .uri("/api/state")
                    .retrieve()
                    .body(new ParameterizedTypeReference<Map<String, Object>>() {});
            Map<String, Object> response = new HashMap<>();
            if (state != null) {
                response.putAll(state);
            }
            response.put("reachable", true);
            return response;
        } catch (Exception ex) {
            log.debug("Local IoT Gateway unreachable: {}", ex.getMessage());
            Map<String, Object> fallback = new HashMap<>();
            fallback.put("reachable", false);
            fallback.put("coreiotConnected", false);
            fallback.put("error", "Local IoT Gateway is offline or unreachable");
            return fallback;
        }
    }

    public Map<String, Object> muteBuzzer() {
        RestClient.RequestBodySpec req = restClient.post()
                .uri("/api/mute")
                .contentType(MediaType.APPLICATION_JSON);

        if (!gatewayToken.isEmpty()) {
            req = req.header("X-Gateway-Token", gatewayToken);
        }

        Map<String, Object> body = req.body(Map.of())
                .retrieve()
                .body(new ParameterizedTypeReference<Map<String, Object>>() {});
        return body != null ? body : Map.of("queued", true);
    }
}
