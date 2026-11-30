/* Link probe (#723): a bare-metal image whose code needs the 64-bit modulo helper. */
unsigned long long probe_mod(unsigned long long a, unsigned long long b) { return a % b; }
void _start(void) { volatile unsigned long long r = probe_mod(10, 3); (void)r; for (;;) {} }
