client<llm> Example {
  provider openai
  options {
    model gpt-3.5-turbo
    base_url https://example.org:8443/v1 // Retain the comment as trivia.
    api_key env.EXAMPLE_KEY
  }
}
