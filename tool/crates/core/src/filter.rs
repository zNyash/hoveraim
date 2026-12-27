//! The filter's settings, as the log header and the simulator config spell them.

use serde::{Deserialize, Serialize};

/// All filter settings. Mirrors `src/HoverAim.Core/Filter/FilterParams.cs`: the JSON
/// names and the field order are the C# ones.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "PascalCase", default)]
pub struct FilterParams {
    /// Smoothing cutoff when the pen is still (Hz). Lower is heavier.
    pub shake_smoothing_hz: f64,
    /// Cutoff added per mm/s of pen speed (Hz per mm/s).
    pub speed_release: f64,
    /// Extra heaviness while decelerating, at full braking strength.
    pub braking_weight: f64,
    /// Deceleration (mm/s²) that counts as full braking strength.
    pub braking_ref_accel: f64,
    /// 0..1, extra sideways smoothing during stream-like movement.
    pub stream_steadiness: f64,
    /// Whether the filter predicts ahead.
    pub prediction_enabled: bool,
    /// 0..10 ms of prediction.
    pub prediction_ms: f64,
    /// A gap longer than this (pen out of range) restarts the filter at the new position.
    pub gap_reset_ms: f64,
    /// Output rate of the filter.
    pub output_hz: f64,
}

impl Default for FilterParams {
    fn default() -> Self {
        Self {
            shake_smoothing_hz: 6.0,
            speed_release: 0.2,
            braking_weight: 0.0,
            braking_ref_accel: 20000.0,
            stream_steadiness: 0.0,
            prediction_enabled: false,
            prediction_ms: 0.0,
            gap_reset_ms: 25.0,
            output_hz: 1000.0,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn default_filter_params_should_match_the_python_base_defaults() {
        // analysis/hoveraim/settings.py BASE_DEFAULTS
        let python = json!({
            "ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0,
            "BrakingRefAccel": 20000.0, "StreamSteadiness": 0.0, "PredictionEnabled": false,
            "PredictionMs": 0.0, "GapResetMs": 25.0, "OutputHz": 1000.0,
        });
        assert_eq!(serde_json::to_value(FilterParams::default()).unwrap(), python);
    }

    #[test]
    fn filter_params_should_take_defaults_for_missing_keys_when_parsed() {
        let parsed: FilterParams = serde_json::from_str(r#"{"StreamSteadiness": 0.5}"#).unwrap();
        let expected = FilterParams {
            stream_steadiness: 0.5,
            ..FilterParams::default()
        };
        assert_eq!(parsed, expected);
    }

    #[test]
    fn filter_params_should_ignore_unknown_keys_when_parsed() {
        let parsed: FilterParams = serde_json::from_str(r#"{"Foo": 1}"#).unwrap();
        assert_eq!(parsed, FilterParams::default());
    }

    #[test]
    fn filter_params_should_serialize_keys_in_the_csharp_order() {
        let text = serde_json::to_string(&FilterParams::default()).unwrap();
        assert!(
            text.starts_with(r#"{"ShakeSmoothingHz":6.0,"SpeedRelease":0.2,"#),
            "{text}"
        );
    }
}
