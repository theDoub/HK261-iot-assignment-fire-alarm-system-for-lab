package com.firealert.backend.controller;

import java.util.Map;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.firealert.backend.service.GatewayBridgeService;

/**
 * Endpoints for live Laboratory IoT Gateway telemetry and remote buzzer mute.
 */
@RestController
@RequestMapping("/lab")
public class LabController {

    private final GatewayBridgeService gatewayBridgeService;

    public LabController(GatewayBridgeService gatewayBridgeService) {
        this.gatewayBridgeService = gatewayBridgeService;
    }

    @GetMapping("/live")
    public ResponseEntity<Map<String, Object>> getLiveLabState() {
        return ResponseEntity.ok(gatewayBridgeService.getLiveState());
    }

    @PostMapping("/mute")
    public ResponseEntity<Map<String, Object>> muteLabBuzzer() {
        return ResponseEntity.ok(gatewayBridgeService.muteBuzzer());
    }
}
