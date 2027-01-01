//! Runtime microphone ADC identification for MT8519 hardware.
//! On an Echo Dot (5th gen) with the AK5704, direct 96 kHz UL9 capture
//! showed acoustic signals on slots 1–3. Separate left and right test
//! tones returned on slots 4 and 5 (ADR 0035).

use std::fs;
use std::path::Path;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CaptureAdc {
    Tlv320Adc5140,
    Ak5704,
}

/// Identify the ADC from its bound I2C driver.
pub fn detect() -> Option<CaptureAdc> {
    detect_in(Path::new("/sys/bus/i2c/devices"))
}

pub fn detect_in(devices: &Path) -> Option<CaptureAdc> {
    let driver = |device: &str| {
        fs::read_link(devices.join(device).join("driver"))
            .ok()
            .and_then(|p| p.file_name().map(|n| n.to_os_string()))
    };

    let akm = driver("4-0010");
    let ti = driver("4-004c");

    match (
        akm.as_deref().and_then(|n| n.to_str()),
        ti.as_deref().and_then(|n| n.to_str()),
    ) {
        (Some("ak5704"), None) => Some(CaptureAdc::Ak5704),
        (None, Some("tlv320adcx140-codec")) => Some(CaptureAdc::Tlv320Adc5140),
        _ => None,
    }
}

impl CaptureAdc {
    /// Physical capture lanes carrying microphone signals.
    pub const fn mic_lanes(self) -> &'static [usize] {
        match self {
            Self::Tlv320Adc5140 => &[0, 1, 2],
            Self::Ak5704 => &[1, 2, 3],
        }
    }

    /// Physical microphone lane mask.
    pub const fn mic_mask(self) -> u8 {
        match self {
            Self::Tlv320Adc5140 => 0b00000111,
            Self::Ak5704 => 0b00001110,
        }
    }

    /// Playback reference lanes used for echo cancellation.
    pub const fn reference_lanes(self) -> &'static [usize] {
        match self {
            Self::Tlv320Adc5140 => &[4],
            Self::Ak5704 => &[4, 5],
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn bind(root: &Path, device: &str, driver: &str) {
        let path = root.join(device);
        fs::create_dir_all(&path).unwrap();
        symlink(
            format!("/sys/bus/i2c/drivers/{driver}"),
            path.join("driver"),
        )
        .unwrap();
    }

    #[test]
    fn detects_ak5704() {
        let d = tempfile::tempdir().unwrap();
        bind(d.path(), "4-0010", "ak5704");
        assert_eq!(detect_in(d.path()), Some(CaptureAdc::Ak5704));
    }

    #[test]
    fn detects_ti() {
        let d = tempfile::tempdir().unwrap();
        bind(d.path(), "4-004c", "tlv320adcx140-codec");
        assert_eq!(detect_in(d.path()), Some(CaptureAdc::Tlv320Adc5140));
    }

    #[test]
    fn rejects_missing_adc() {
        let d = tempfile::tempdir().unwrap();
        assert_eq!(detect_in(d.path()), None);
    }

    #[test]
    fn rejects_ambiguous_adc() {
        let d = tempfile::tempdir().unwrap();
        bind(d.path(), "4-0010", "ak5704");
        bind(d.path(), "4-004c", "tlv320adcx140-codec");
        assert_eq!(detect_in(d.path()), None);
    }

    #[test]
    fn rejects_unknown_driver() {
        let d = tempfile::tempdir().unwrap();
        bind(d.path(), "4-0010", "unknown");
        assert_eq!(detect_in(d.path()), None);
    }

    #[test]
    fn preserves_ti_mapping() {
        let adc = CaptureAdc::Tlv320Adc5140;
        assert_eq!(adc.mic_lanes(), &[0, 1, 2]);
        assert_eq!(adc.mic_mask(), 0b111);
        assert_eq!(adc.reference_lanes(), &[4]);
    }

    #[test]
    fn uses_measured_ak5704_mapping() {
        let adc = CaptureAdc::Ak5704;
        assert_eq!(adc.mic_lanes(), &[1, 2, 3]);
        assert_eq!(adc.mic_mask(), 0b1110);
        assert_eq!(adc.reference_lanes(), &[4, 5]);
    }

    #[test]
    fn mappings_are_consistent() {
        for adc in [CaptureAdc::Tlv320Adc5140, CaptureAdc::Ak5704] {
            let mask = adc
                .mic_lanes()
                .iter()
                .fold(0u8, |mask, &lane| mask | (1u8 << lane));

            assert_eq!(mask, adc.mic_mask());
            assert_eq!(adc.mic_lanes().len(), 3);

            for &lane in adc.reference_lanes() {
                assert!(lane < 6);
                assert_eq!(mask & (1u8 << lane), 0);
            }
        }
    }
}
