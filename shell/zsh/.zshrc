# The editor's zsh hooks, sourced because the terminal spawns zsh with ZDOTDIR pointing here. The user's own
# config first, then the marks that let the editor capture a command's output: OSC 133 (A prompt start, C command
# start, D command finished with its exit code) and OSC 7771 E (the exact command line, "ran as"). Every mark
# carries this terminal's nonce as its last field; the editor strips marks without it. The nonce is read from the
# environment once and unset, so it does not leak into every command's environment.
[ -f "$HOME/.zshrc" ] && source "$HOME/.zshrc"

_lgp7_nonce="${LGP7_TERM_NONCE:-}"
unset LGP7_TERM_NONCE

if [ -n "$_lgp7_nonce" ]; then
  _lgp7_precmd() {
    local exit="$?"
    printf '\033]133;D;%s;%s\033\\' "$exit" "$_lgp7_nonce"
    printf '\033]133;A;%s\033\\' "$_lgp7_nonce"
  }
  _lgp7_preexec() {
    printf '\033]133;C;%s\033\\' "$_lgp7_nonce"
    printf '\033]7771;lgp7;E;%s;%s\033\\' "$1" "$_lgp7_nonce"
  }
  # Prepended, so $? in precmd is still the last command's exit status (the user's own hooks may run after ours).
  precmd_functions=(_lgp7_precmd $precmd_functions)
  preexec_functions+=(_lgp7_preexec)
fi
