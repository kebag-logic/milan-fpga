# Stage 12 of scripts/move_proof.sh: print every line of a SystemVerilog file after the context it starts in,
#   <context> TAB <line>
# The context is C when the line starts inside a block comment, else -, followed by the stack of the
# conditional directives around it, outermost first, such as "ifndef SYNTHESIS|ifdef A,else". Two copies of a
# line are the same moved line only when their contexts are equal too, so a line that leaves or enters a
# conditional or a comment is a changed line. A conditional directive that is not the first token of its
# line, or names no macro on its own line, cannot be followed by text: the scan exits 2 and says where.

function stop(message) {
  printf "%s:%d: %s\n", FILENAME, FNR, message > "/dev/stderr"
  stopped = 1
  exit 2
}

function stack_text(    level, text) {
  text = ""
  for (level = 1; level <= depth; level++) text = text (level > 1 ? "|" : "") open[level]
  return text
}

function directive(word, rest,    name) {  # one conditional directive; rest is the text after its word
  name = rest
  sub(/^[ \t]+/, "", name)
  match(name, /^[A-Za-z_][A-Za-z0-9_$]*/)
  name = substr(name, 1, RLENGTH)
  if (word == "ifdef" || word == "ifndef") {
    if (name == "") stop("`" word " names no macro on its line")
    open[++depth] = word " " name
  } else if (depth == 0) {
    stop("`" word " outside every conditional")
  } else if (word == "elsif") {
    if (name == "") stop("`elsif names no macro on its line")
    open[depth] = open[depth] ",elsif " name
  } else if (word == "else") {
    open[depth] = open[depth] ",else"
  } else {
    depth--
  }
}

function scan(line,    rest, start, token, word, after) {  # follow the comment and directive state through one line
  rest = line
  while (rest != "") {
    if (in_comment) {
      start = index(rest, "*/")
      if (start == 0) return
      in_comment = 0
      rest = substr(rest, start + 2)
      continue
    }
    if (!match(rest, /\/\/|\/\*|"|`(ifdef|ifndef|elsif|else|endif)/)) return
    token = substr(rest, RSTART, RLENGTH)
    if (token == "//") return
    if (token == "/*") { in_comment = 1; rest = substr(rest, RSTART + 2); continue }
    if (token == "\"") {
      rest = substr(rest, RSTART + 1)
      if (!match(rest, /^([^"\\]|\\.)*"/)) return
      rest = substr(rest, RLENGTH + 1)
      continue
    }
    word = substr(token, 2)
    after = substr(rest, RSTART + RLENGTH)
    if (after ~ /^[A-Za-z0-9_$]/) { rest = after; continue }  # a macro named like `elsewhere, not a directive
    if (substr(line, 1, length(line) - length(rest) + RSTART - 1) !~ /^[ \t]*$/) {
      stop("`" word " is not the first token of its line")
    }
    rest = after
    directive(word, rest)
    if (word != "else" && word != "endif") {
      sub(/^[ \t]+[A-Za-z_][A-Za-z0-9_$]*/, "", rest)
    }
  }
}

{
  printf "%s%s\t%s\n", (in_comment ? "C" : "-"), stack_text(), $0
  scan($0)
}

END {
  if (!stopped && depth > 0) stop("the file ends inside `" open[depth])
  if (!stopped && in_comment) stop("the file ends inside a block comment")
}
