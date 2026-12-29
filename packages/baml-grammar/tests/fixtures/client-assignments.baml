client Primary = openai.ResponsesClient.new(
  model = "gpt-4o-mini",
  api_key = "fake",
);

client Secondary = Primary;

client Configured = openai.ResponsesClient {
  model: "gpt-4o-mini",
  api_key: "fake",
  store: false,
  capture_wire: false,
};
