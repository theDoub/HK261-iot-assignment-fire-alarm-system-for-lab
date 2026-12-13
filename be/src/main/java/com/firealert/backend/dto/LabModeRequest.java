package com.firealert.backend.dto;

import lombok.Data;

@Data
public class LabModeRequest {
    private Boolean enabled;
    private String muteUntil;
}
