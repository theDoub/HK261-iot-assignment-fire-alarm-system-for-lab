#pragma once

// Initialise both GPIOs off before starting the safety task.
void outputsBegin();

// Only the safety task writes these pins after initialisation.
void setOutputs(bool buzzer, bool led);
