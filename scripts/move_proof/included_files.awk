# Stage 12 of scripts/move_proof.sh: read the `line markers of `verilator -E` and print every file the
# preprocessor entered, once each, as it names them. The files entered while the parent's file is open, at
# any depth, also go to the file named by the variable headers: the parent's headers.
#
#   awk -f included_files.awk -v parent=FILE -v sources=LIST -v headers=OUT preprocessed.v
#
# A marker ends in 1 when the preprocessor enters a file, 2 when it returns to one after an include, and 0
# otherwise. A record source is entered at the outermost level, so its marker starts the stack afresh.

BEGIN {
  while ((getline name < sources) > 0) source[name] = 1
  close(sources)
  printf "" > headers
}

/^`line [0-9]+ "[^"]*" [012]$/ {
  file = $0
  sub(/^`line [0-9]+ "/, "", file)
  sub(/" [012]$/, "", file)
  flag = substr($0, length($0))
  if (flag == "1" && (file in source)) depth = 0
  if (flag == "1") stack[++depth] = file
  if (flag == "2") depth--
  if (!(file in seen)) {
    seen[file] = 1
    print file
  }
  if (flag == "1" && depth > 1 && stack[1] == parent && !(file in header)) {
    header[file] = 1
    print file > headers
  }
}
