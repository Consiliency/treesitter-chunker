function Label(text: string) -> string {
  client: "openai/gpt-4o-mini"
  prompt: `Label ${text}`
}

function Check(reply: string) -> string {
  let request = Label @spec("example")
  Label@parse(reply)
}

function MakeAdder() -> (
  left: int,
  right: int,
) -> int throws never {
  (left: int, right: int) -> { left + right }
}
