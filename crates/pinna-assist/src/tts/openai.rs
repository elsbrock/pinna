//! The OpenAI-compatible text-to-speech adapter: `POST {base}/audio/speech`
//! (ADR 0017 §"The pipeline").
//!
//! The JSON body carries the model, the voice, the text and the MP3 format.
//! The speed is sent only when it isn't 100 percent and the delivery
//! instructions only when they aren't empty, so the defaults match the
//! request before the settings existed (ADR 0017 §"The pipeline"). The audio
//! is streamed, so the request only waits for the response headers.

use futures_core::future::BoxFuture;
use serde::Serialize;

use crate::{
    config::{TtsFormat, TtsOptions},
    error::{ProviderError, Slot},
    http::Endpoint,
    reply::{AudioBody, AudioKind, SpeechAudio},
    tts::{Tts, body_stream},
};

/// One OpenAI-compatible speech endpoint.
pub struct OpenAiTts {
    endpoint: Endpoint,
    model: String,
    voice: String,
    speed_percent: u16,
    format: TtsFormat,
    instructions: String,
}

#[derive(Serialize)]
struct Request<'a> {
    model: &'a str,
    voice: &'a str,
    input: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    speed: Option<f32>,
    response_format: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    instructions: Option<&'a str>,
}

impl OpenAiTts {
    pub fn new(
        endpoint: Endpoint,
        model: impl Into<String>,
        voice: impl Into<String>,
        options: TtsOptions,
    ) -> Self {
        Self {
            endpoint,
            model: model.into(),
            voice: voice.into(),
            speed_percent: options.speed_percent,
            format: options.format,
            instructions: options.instructions,
        }
    }
}

impl Tts for OpenAiTts {
    fn speak<'a>(&'a self, text: &'a str) -> BoxFuture<'a, Result<SpeechAudio, ProviderError>> {
        Box::pin(async move {
            let url = self.endpoint.url("/audio/speech");
            let speed =
                (self.speed_percent != 100).then_some(f32::from(self.speed_percent) / 100.0);
            let instructions =
                (!self.instructions.is_empty()).then_some(self.instructions.as_str());
            let request = self.endpoint.http.post(url).json(&Request {
                model: &self.model,
                voice: &self.voice,
                input: text,
                speed,
                response_format: self.format.wire_name(),
                instructions,
            });
            let response = self.endpoint.send(request, Slot::Tts).await?;
            Ok(SpeechAudio {
                kind: AudioKind::Sentence,
                mime: Some("audio/mpeg".into()),
                body: AudioBody::Stream(body_stream(response)),
            })
        })
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use bytes::Bytes;
    use futures_util::StreamExt;
    use pinna_http::{
        ClientKind, Secret, client,
        reqwest::{Method, StatusCode},
    };

    use super::*;
    use crate::{
        error::Reason,
        http::Auth,
        presets::PresetId,
        testing::{FakeResponse, FakeServer},
    };

    fn adapter_with(server: &FakeServer, options: TtsOptions) -> OpenAiTts {
        let endpoint = Endpoint::new(
            client(ClientKind::Provider { read: None }),
            &server.url(""),
            Auth::Bearer(Secret::new("sk-tts")),
            PresetId::OpenAi,
            || true,
        );
        OpenAiTts::new(endpoint, "tts-1", "nova", options)
    }

    fn adapter(server: &FakeServer) -> OpenAiTts {
        adapter_with(server, TtsOptions::default())
    }

    fn script_audio(server: &FakeServer) {
        server.script(
            Method::POST,
            "/audio/speech",
            FakeResponse::new(StatusCode::OK, "audio").header("content-type", "audio/mpeg"),
        );
    }

    fn sent_body(server: &FakeServer) -> serde_json::Value {
        serde_json::from_slice(&server.requests().last().unwrap().body).unwrap()
    }

    #[tokio::test]
    async fn the_body_carries_the_model_voice_and_mp3() {
        let server = FakeServer::start().await;
        script_audio(&server);

        adapter(&server).speak("Hello there.").await.unwrap();

        let requests = server.requests();
        let request = requests.last().unwrap();
        assert_eq!(request.path, "/audio/speech");
        assert_eq!(request.header("authorization"), Some("Bearer sk-tts"));
        let sent = sent_body(&server);
        assert_eq!(sent["model"], "tts-1");
        assert_eq!(sent["voice"], "nova");
        assert_eq!(sent["input"], "Hello there.");
        assert_eq!(sent["response_format"], "mp3");
        assert!(sent.get("speed").is_none(), "{sent}");
        assert!(sent.get("instructions").is_none(), "{sent}");
    }

    #[tokio::test]
    async fn normal_speed_is_omitted_but_instructions_are_sent() {
        let server = FakeServer::start().await;
        script_audio(&server);
        let tts = adapter_with(
            &server,
            TtsOptions {
                speed_percent: 100,
                format: TtsFormat::Mp3,
                instructions: "Speak warmly.".into(),
            },
        );

        tts.speak("Hello there.").await.unwrap();

        let sent = sent_body(&server);
        assert!(sent.get("speed").is_none(), "{sent}");
        assert_eq!(sent["response_format"], "mp3");
        assert_eq!(sent["instructions"], "Speak warmly.");
    }

    #[tokio::test]
    async fn a_changed_speed_is_sent_but_empty_instructions_are_omitted() {
        let server = FakeServer::start().await;
        script_audio(&server);
        let tts = adapter_with(
            &server,
            TtsOptions {
                speed_percent: 150,
                format: TtsFormat::Mp3,
                instructions: String::new(),
            },
        );

        tts.speak("Hello there.").await.unwrap();

        let sent = sent_body(&server);
        assert_eq!(sent["speed"], 1.5);
        assert_eq!(sent["response_format"], "mp3");
        assert!(sent.get("instructions").is_none(), "{sent}");
    }

    #[tokio::test]
    async fn the_options_reach_the_body() {
        let server = FakeServer::start().await;
        script_audio(&server);
        let tts = adapter_with(
            &server,
            TtsOptions {
                speed_percent: 150,
                format: TtsFormat::Mp3,
                instructions: "Speak warmly.".into(),
            },
        );

        tts.speak("Hello there.").await.unwrap();

        let sent = sent_body(&server);
        assert_eq!(sent["speed"], 1.5);
        assert_eq!(sent["response_format"], "mp3");
        assert_eq!(sent["instructions"], "Speak warmly.");
    }

    #[tokio::test]
    async fn a_chunked_body_streams_in_order() {
        let server = FakeServer::start().await;
        server.script(
            Method::POST,
            "/audio/speech",
            FakeResponse::chunked(
                StatusCode::OK,
                ["one", "two", "three"],
                Duration::from_millis(1),
            ),
        );

        let audio = adapter(&server).speak("Hi").await.unwrap();
        assert_eq!(audio.kind, AudioKind::Sentence);
        assert_eq!(audio.mime.as_deref(), Some("audio/mpeg"));

        let AudioBody::Stream(stream) = audio.body else {
            panic!("text-to-speech returns a stream");
        };
        let chunks: Vec<Bytes> = stream.map(|chunk| chunk.unwrap()).collect().await;
        let mut body = Vec::new();
        for chunk in chunks {
            body.extend_from_slice(&chunk);
        }
        assert_eq!(body, b"onetwothree");
    }

    #[tokio::test]
    async fn a_429_is_an_http_error() {
        let server = FakeServer::start().await;
        server.script_status(Method::POST, "/audio/speech", StatusCode::TOO_MANY_REQUESTS);

        let error = adapter(&server).speak("Hi").await.err().unwrap();
        assert_eq!(
            error,
            ProviderError::new(Slot::Tts, PresetId::OpenAi, Reason::Http(429))
        );
    }
}
