//! Shared validation for device commands (ADR 0017).

pub fn percent(name: &str, v: u32) -> Result<u8, String> {
    if v <= 100 {
        Ok(v as u8)
    } else {
        Err(format!("{name} must be between 0 and 100"))
    }
}

/// The ring's brightness: never dark, so that the ring can show that the
/// satellite listens (ADR 0007).
pub fn led_brightness(v: u32) -> Result<u8, String> {
    let min = pinna_esphome::LED_BRIGHTNESS_MIN;
    match u8::try_from(v) {
        Ok(v) if (min..=100).contains(&v) => Ok(v),
        _ => Err(format!("led_brightness must be between {min} and 100")),
    }
}

/// The longest address Pinna stores or plays.
pub const URL_MAX: usize = 2048;

pub fn media_url(s: &str) -> Result<String, String> {
    let url = s.trim();
    if url.len() <= URL_MAX
        && url::Url::parse(url).is_ok_and(|u| matches!(u.scheme(), "http" | "https"))
    {
        Ok(url.to_owned())
    } else {
        Err(format!(
            "the URL must start with http:// or https:// and be at most {URL_MAX} characters"
        ))
    }
}

/// The longest device timer.
pub const TIMER_SECONDS_MAX: u32 = 24 * 60 * 60;
/// At most this many device timers run at once.
pub const TIMERS_MAX: usize = 10;
/// The longest timer name, in characters.
pub const TIMER_NAME_MAX: usize = 40;

/// A device timer's length, or why it can't be one.
pub fn timer_seconds(seconds: u32) -> Result<u32, String> {
    if (1..=TIMER_SECONDS_MAX).contains(&seconds) {
        Ok(seconds)
    } else {
        Err(format!(
            "A timer must be between 1 second and {} hours.",
            TIMER_SECONDS_MAX / 3600
        ))
    }
}

/// The longest text `speak` says.
pub const SPEAK_MAX: usize = 500;

/// A text for the assistant's voice to say, trimmed.
pub fn speak_text(s: &str) -> Result<String, String> {
    let text = s.trim();
    if text.is_empty() {
        return Err("Enter the text to say.".into());
    }
    if text.chars().count() > SPEAK_MAX {
        return Err(format!(
            "The text to say is at most {SPEAK_MAX} characters."
        ));
    }
    Ok(text.to_owned())
}

/// The longest question typed on the dashboard.
pub const QUESTION_MAX: usize = 1_000;

/// A typed question, trimmed.
pub fn question(s: &str) -> Result<String, String> {
    let question = s.trim();
    if question.is_empty() {
        return Err("Type a question.".into());
    }
    if question.chars().count() > QUESTION_MAX {
        return Err(format!("A question is at most {QUESTION_MAX} characters."));
    }
    Ok(question.to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn percentage_bounds() {
        assert_eq!(percent("volume", 0), Ok(0));
        assert_eq!(percent("volume", 100), Ok(100));
        assert_eq!(
            percent("volume", 101).unwrap_err(),
            "volume must be between 0 and 100"
        );
    }

    #[test]
    fn the_ring_cannot_be_set_dark() {
        assert_eq!(led_brightness(10), Ok(10));
        assert_eq!(led_brightness(100), Ok(100));
        for v in [0, 9, 101, 256 + 50] {
            assert_eq!(
                led_brightness(v).unwrap_err(),
                "led_brightness must be between 10 and 100"
            );
        }
    }

    #[test]
    fn playback_urls() {
        assert_eq!(
            media_url(" https://radio.test/ ").unwrap(),
            "https://radio.test/"
        );
        let full = format!("http://x/{}", "a".repeat(2039));
        assert!(media_url(&full).is_ok());
        assert!(media_url(&(full + "a")).is_err());
        assert!(media_url("file:///etc/hosts").is_err());
    }

    #[test]
    fn typed_questions() {
        assert_eq!(question(" What time is it? ").unwrap(), "What time is it?");
        assert_eq!(question("\t").unwrap_err(), "Type a question.");
        assert!(question(&"ß".repeat(QUESTION_MAX)).is_ok());
        assert_eq!(
            question(&"ß".repeat(QUESTION_MAX + 1)).unwrap_err(),
            "A question is at most 1000 characters."
        );
    }

    #[test]
    fn spoken_texts() {
        assert_eq!(speak_text("  Hello.  ").unwrap(), "Hello.");
        assert_eq!(speak_text(" \n ").unwrap_err(), "Enter the text to say.");
        assert!(speak_text(&"ä".repeat(SPEAK_MAX)).is_ok());
        assert_eq!(
            speak_text(&"ä".repeat(SPEAK_MAX + 1)).unwrap_err(),
            "The text to say is at most 500 characters."
        );
    }
}
