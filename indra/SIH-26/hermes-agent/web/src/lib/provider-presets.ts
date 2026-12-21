// Custom OpenAI-compatible endpoint presets (keep release builds free of hackathon-only model IDs).
export interface EndpointPreset {
  name: string;
  base_url: string;
  model: string;
}

export const ENDPOINT_PRESETS: EndpointPreset[] = [
  { name: "Local llama.cpp", base_url: "http://127.0.0.1:8080/v1", model: "" },
  { name: "Local Ollama", base_url: "http://127.0.0.1:11434/v1", model: "" },
];
