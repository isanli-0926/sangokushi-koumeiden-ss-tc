
#include <CoreFoundation/CoreFoundation.h>
#include <stdio.h>
#include <stdlib.h>
int main(void) {
    size_t cap = 1<<20, len = 0, n;
    char *buf = malloc(cap);
    while ((n = fread(buf + len, 1, cap - len, stdin)) > 0) {
        len += n;
        if (len == cap) { cap *= 2; buf = realloc(buf, cap); }
    }
    CFStringRef s = CFStringCreateWithBytes(kCFAllocatorDefault, (const UInt8*)buf, len, kCFStringEncodingUTF8, false);
    CFMutableStringRef ms = CFStringCreateMutableCopy(kCFAllocatorDefault, 0, s);
    CFRelease(s);
    CFStringTransform(ms, NULL, CFSTR("Simplified-Traditional"), false);
    CFIndex maxSz = CFStringGetMaximumSizeForEncoding(CFStringGetLength(ms), kCFStringEncodingUTF8) + 1;
    char *out = malloc(maxSz);
    if (CFStringGetCString(ms, out, maxSz, kCFStringEncodingUTF8)) {
        fputs(out, stdout);
    }
    free(out); free(buf); CFRelease(ms);
    return 0;
}
