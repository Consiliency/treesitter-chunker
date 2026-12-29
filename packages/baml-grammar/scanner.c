#include "tree_sitter/parser.h"
#include <string.h>

enum TokenType {
  COMPANION_AT,
  TYPE_BINDING_KEYWORD,
  CONFIG_URL,
  MALFORMED_CLIENT_KEYWORD,
  ERROR_RECOVERY,
};

void *tree_sitter_baml_external_scanner_create(void) { return NULL; }

void tree_sitter_baml_external_scanner_destroy(void *payload) { (void)payload; }

unsigned tree_sitter_baml_external_scanner_serialize(void *payload, char *buffer) {
  (void)payload;
  (void)buffer;
  return 0;
}

void tree_sitter_baml_external_scanner_deserialize(void *payload,
                                                  const char *buffer,
                                                  unsigned length) {
  (void)payload;
  (void)buffer;
  (void)length;
}

static bool scan_companion_at(TSLexer *lexer) {
  lexer->advance(lexer, false);
  if (lexer->lookahead == '@') {
    return false;
  }
  lexer->result_symbol = COMPANION_AT;
  return true;
}

static bool is_space(int32_t ch) {
  return ch == ' ' || (ch >= '\t' && ch <= '\r');
}

static bool is_word_start(int32_t ch) {
  return ch == '_' || (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z');
}

static bool is_word_continue(int32_t ch) {
  return is_word_start(ch) || (ch >= '0' && ch <= '9') || ch == '-' ||
         ch == '$';
}

static bool scan_text(TSLexer *lexer, const char *text) {
  for (; *text; ++text) {
    if (lexer->lookahead != *text) {
      return false;
    }
    lexer->advance(lexer, false);
  }
  return true;
}

// Used after marking a token end: the parser still reads this trivia.
static bool skip_trivia(TSLexer *lexer) {
  for (;;) {
    while (is_space(lexer->lookahead)) {
      lexer->advance(lexer, false);
    }
    if (lexer->lookahead != '/') {
      return true;
    }
    lexer->advance(lexer, false);
    if (lexer->lookahead == '/') {
      while (!lexer->eof(lexer) && lexer->lookahead != '\n') {
        lexer->advance(lexer, false);
      }
    } else if (lexer->lookahead == '*') {
      lexer->advance(lexer, false);
      for (;;) {
        if (lexer->eof(lexer)) {
          return false;
        }
        bool star = lexer->lookahead == '*';
        lexer->advance(lexer, false);
        if (star && lexer->lookahead == '/') {
          lexer->advance(lexer, false);
          break;
        }
      }
    } else {
      return false;
    }
  }
}

static bool scan_type_binding(TSLexer *lexer) {
  if (!scan_text(lexer, "type") || is_word_continue(lexer->lookahead)) {
    return false;
  }
  lexer->mark_end(lexer);
  if (!skip_trivia(lexer)) {
    return false;
  }
  if (lexer->lookahead == '$') {
    lexer->advance(lexer, false);
  }
  if (!is_word_start(lexer->lookahead)) {
    return false;
  }
  do {
    lexer->advance(lexer, false);
  } while (is_word_continue(lexer->lookahead));
  if (!skip_trivia(lexer)) {
    return false;
  }
  if (lexer->lookahead == '=') {
    lexer->advance(lexer, false);
    if (lexer->lookahead == '=') {
      return false;
    }
  } else if (!scan_text(lexer, "extends") || is_word_continue(lexer->lookahead)) {
    return false;
  }
  lexer->result_symbol = TYPE_BINDING_KEYWORD;
  return true;
}

static bool is_url_char(int32_t ch) {
  if (!ch || is_space(ch)) {
    return false;
  }
  switch (ch) {
    case '#':
    case '@':
    case '{':
    case '}':
    case '(':
    case ')':
    case '[':
    case ']':
    case '<':
    case '>':
    case ',':
    case '\'':
    case '"':
    case ';':
      return false;
    default:
      return true;
  }
}

static bool scan_config_url(TSLexer *lexer) {
  for (const char *ch = "http"; *ch; ++ch) {
    if (lexer->lookahead != *ch && lexer->lookahead != *ch - 'a' + 'A') {
      return false;
    }
    lexer->advance(lexer, false);
  }
  if (lexer->lookahead == 's' || lexer->lookahead == 'S') {
    lexer->advance(lexer, false);
  }
  if (!scan_text(lexer, "://")) {
    return false;
  }
  bool has_value = false;
  lexer->mark_end(lexer);
  while (is_url_char(lexer->lookahead)) {
    bool slash = lexer->lookahead == '/';
    lexer->advance(lexer, false);
    if (slash && (lexer->lookahead == '/' || lexer->lookahead == '*')) {
      break;
    }
    has_value = true;
    lexer->mark_end(lexer);
  }
  lexer->result_symbol = CONFIG_URL;
  return has_value;
}

static unsigned scan_word(TSLexer *lexer) {
  if (!is_word_start(lexer->lookahead)) {
    return 0;
  }
  unsigned length = 0;
  do {
    lexer->advance(lexer, false);
    ++length;
  } while (is_word_continue(lexer->lookahead));
  return length;
}

static bool starts_expression_suffix(TSLexer *lexer) {
  char word[12];
  unsigned i = 0;
  while (is_word_continue(lexer->lookahead)) {
    if (i == sizeof(word) - 1) {
      return false;
    }
    word[i++] = (char)lexer->lookahead;
    lexer->advance(lexer, false);
  }
  word[i] = 0;
  return strcmp(word, "is") == 0 || strcmp(word, "instanceof") == 0 ||
         strcmp(word, "catch") == 0 || strcmp(word, "catch_all") == 0;
}

// A missing quote in a simple named argument can make the initializer
// consume later declarations as string contents. Leave more complex
// arguments to the ordinary expression grammar.
static bool has_broken_string_argument(TSLexer *lexer) {
  if (!skip_trivia(lexer) || !scan_word(lexer)) {
    return false;
  }
  while (lexer->lookahead == '.') {
    lexer->advance(lexer, false);
    if (!scan_word(lexer)) {
      return false;
    }
  }
  if (!skip_trivia(lexer) || lexer->lookahead != '(') {
    return false;
  }
  do {
    lexer->advance(lexer, false);
    if (!skip_trivia(lexer) || !scan_word(lexer) || !skip_trivia(lexer) ||
        lexer->lookahead != '=') {
      return false;
    }
    lexer->advance(lexer, false);
    if (!skip_trivia(lexer)) {
      return false;
    }
    if (lexer->lookahead != '"') {
      int32_t first = lexer->lookahead;
      unsigned length = scan_word(lexer);
      return length > 0 && lexer->lookahead == '"' &&
             !(length == 1 && (first == 'b' || first == 'r'));
    }
    lexer->advance(lexer, false);
    bool multiline = false;
    while (lexer->lookahead != '"') {
      if (lexer->eof(lexer)) {
        return false;
      }
      if (lexer->lookahead == '\\') {
        lexer->advance(lexer, false);
        if (lexer->eof(lexer)) {
          return false;
        }
      }
      multiline |= lexer->lookahead == '\n';
      lexer->advance(lexer, false);
    }
    lexer->advance(lexer, false);
    if (multiline && is_word_start(lexer->lookahead)) {
      return !starts_expression_suffix(lexer);
    }
  } while (skip_trivia(lexer) && lexer->lookahead == ',');
  return false;
}

static bool scan_malformed_client_keyword(TSLexer *lexer) {
  if (!scan_text(lexer, "client") || is_word_continue(lexer->lookahead)) {
    return false;
  }
  lexer->mark_end(lexer);
  if (!skip_trivia(lexer)) {
    return false;
  }
  if (lexer->lookahead == '$') {
    lexer->advance(lexer, false);
  }
  if (!scan_word(lexer) || !skip_trivia(lexer) || lexer->lookahead != '=') {
    return false;
  }
  lexer->advance(lexer, false);
  if (lexer->lookahead == '=' || !has_broken_string_argument(lexer)) {
    return false;
  }
  lexer->result_symbol = MALFORMED_CLIENT_KEYWORD;
  return true;
}

bool tree_sitter_baml_external_scanner_scan(void *payload, TSLexer *lexer,
                                          const bool *valid_symbols) {
  (void)payload;
  // Tree-sitter enables the unused sentinel during error recovery only.
  if (valid_symbols[ERROR_RECOVERY]) {
    return false;
  }
  while (lexer->lookahead == ' ' || lexer->lookahead == '\t') {
    lexer->advance(lexer, true);
  }
  if (valid_symbols[COMPANION_AT] && lexer->lookahead == '@') {
    return scan_companion_at(lexer);
  }
  if (valid_symbols[TYPE_BINDING_KEYWORD] || valid_symbols[CONFIG_URL] ||
      valid_symbols[MALFORMED_CLIENT_KEYWORD]) {
    while (is_space(lexer->lookahead)) {
      lexer->advance(lexer, true);
    }
    if (valid_symbols[MALFORMED_CLIENT_KEYWORD] && lexer->lookahead == 'c') {
      return scan_malformed_client_keyword(lexer);
    }
    if (valid_symbols[TYPE_BINDING_KEYWORD] && lexer->lookahead == 't') {
      return scan_type_binding(lexer);
    }
    if (valid_symbols[CONFIG_URL] &&
        (lexer->lookahead == 'h' || lexer->lookahead == 'H')) {
      return scan_config_url(lexer);
    }
  }
  return false;
}
