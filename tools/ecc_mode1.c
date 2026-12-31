/*
 * ECMA-130 / Yellow Book CD-ROM Mode 1 (2352-byte sector) EDC + P/Q ECC tool.
 *
 * Modes:
 *   ecc_mode1 verify <orig_track1.bin>
 *       Recomputes bytes 0..15 and 2064..2351 from user data (16..2063) for every
 *       sector in orig_track1.bin and verifies 100% bit-for-bit equality.
 *
 *   ecc_mode1 encode <in_2048.iso> <out_2352.bin> [postgap_sectors=150]
 *       Converts a 2048-byte/sector ISO image into a valid Mode 1 2352-byte/sector
 *       Saturn BIN image (appending zero-data postgap sectors with valid MSF/EDC/ECC).
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t edc_lut[256];
static uint8_t  ecc_f_lut[256];
static uint8_t  ecc_b_lut[256];

static void init_tables(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t edc = i;
        for (int j = 0; j < 8; j++) {
            edc = (edc >> 1) ^ ((edc & 1) ? 0xD8018001u : 0u);
        }
        edc_lut[i] = edc;

        uint32_t f = (i << 1) ^ ((i & 0x80) ? 0x11Du : 0u);
        ecc_f_lut[i] = (uint8_t)f;
        ecc_b_lut[i ^ f] = (uint8_t)i;
    }
}

static uint8_t to_bcd(uint32_t v) {
    return (uint8_t)(((v / 10u) << 4) | (v % 10u));
}

static uint32_t compute_edc(const uint8_t *src, size_t len) {
    uint32_t edc = 0;
    for (size_t i = 0; i < len; i++) {
        edc = (edc >> 8) ^ edc_lut[(edc ^ src[i]) & 0xFFu];
    }
    return edc;
}

static void ecc_write_pq(
    const uint8_t *src,
    uint32_t major_count,
    uint32_t minor_count,
    uint32_t major_mult,
    uint32_t minor_inc,
    uint8_t *dest
) {
    uint32_t size = major_count * minor_count;
    for (uint32_t major = 0; major < major_count; major++) {
        uint32_t index = (major >> 1) * major_mult + (major & 1u);
        uint8_t ecc_a = 0;
        uint8_t ecc_b = 0;
        for (uint32_t minor = 0; minor < minor_count; minor++) {
            uint8_t temp = src[index];
            index += minor_inc;
            if (index >= size) index -= size;
            ecc_a ^= temp;
            ecc_b ^= temp;
            ecc_a = ecc_f_lut[ecc_a];
        }
        ecc_a = ecc_b_lut[ecc_f_lut[ecc_a] ^ ecc_b];
        dest[major] = ecc_a;
        dest[major + major_count] = ecc_a ^ ecc_b;
    }
}

static void build_mode1_sector(uint8_t sec[2352], uint32_t lba, const uint8_t user2048[2048]) {
    static const uint8_t SYNC[12] = {
        0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00
    };
    memcpy(sec, SYNC, 12);

    uint32_t msf = lba + 150u;
    sec[12] = to_bcd(msf / 4500u);
    sec[13] = to_bcd((msf / 75u) % 60u);
    sec[14] = to_bcd(msf % 75u);
    sec[15] = 0x01; /* Mode 1 */

    memcpy(sec + 16, user2048, 2048);

    uint32_t edc = compute_edc(sec, 2064);
    sec[2064] = (uint8_t)(edc & 0xFFu);
    sec[2065] = (uint8_t)((edc >> 8) & 0xFFu);
    sec[2066] = (uint8_t)((edc >> 16) & 0xFFu);
    sec[2067] = (uint8_t)((edc >> 24) & 0xFFu);

    memset(sec + 2068, 0, 8);

    /* P-parity: 86 bytes/row * 24 rows -> 172 bytes at offset 2076 */
    ecc_write_pq(sec + 12, 86, 24, 2, 86, sec + 2076);
    /* Q-parity: 52 bytes/diag * 43 words -> 104 bytes at offset 2248 */
    ecc_write_pq(sec + 12, 52, 43, 86, 88, sec + 2248);
}

static int cmd_verify(const char *bin_path) {
    FILE *f = fopen(bin_path, "rb");
    if (!f) { perror("fopen"); return 1; }
    uint8_t orig[2352], rebuilt[2352];
    uint32_t lba = 0, mismatches = 0;
    while (fread(orig, 1, 2352, f) == 2352) {
        build_mode1_sector(rebuilt, lba, orig + 16);
        if (memcmp(orig, rebuilt, 2352) != 0) {
            if (mismatches < 5) {
                fprintf(stderr, "Mismatch at LBA %u\n", lba);
                for (int i = 0; i < 2352; i++) {
                    if (orig[i] != rebuilt[i]) {
                        fprintf(stderr, "  first diff @ byte %d: orig=%02x rebuilt=%02x\n", i, orig[i], rebuilt[i]);
                        break;
                    }
                }
            }
            mismatches++;
        }
        lba++;
    }
    fclose(f);
    printf("Verified %u Mode 1 sectors: %u mismatches.\n", lba, mismatches);
    return mismatches ? 2 : 0;
}

static int cmd_encode(const char *iso_path, const char *out_path, uint32_t postgap) {
    FILE *fin = (strcmp(iso_path, "-") == 0) ? stdin : fopen(iso_path, "rb");
    if (!fin) { perror("fopen iso"); return 1; }
    FILE *fout = fopen(out_path, "wb");
    if (!fout) { perror("fopen out"); if (fin != stdin) fclose(fin); return 1; }

    uint8_t user[2048], sec[2352];
    uint32_t lba = 0;
    size_t n;
    while ((n = fread(user, 1, 2048, fin)) > 0) {
        if (n < 2048) memset(user + n, 0, 2048 - n);
        build_mode1_sector(sec, lba++, user);
        if (fwrite(sec, 1, 2352, fout) != 2352) { perror("fwrite"); if (fin != stdin) fclose(fin); fclose(fout); return 1; }
    }
    memset(user, 0, 2048);
    for (uint32_t i = 0; i < postgap; i++) {
        build_mode1_sector(sec, lba++, user);
        if (fwrite(sec, 1, 2352, fout) != 2352) { perror("fwrite"); if (fin != stdin) fclose(fin); fclose(fout); return 1; }
    }
    if (fin != stdin) fclose(fin);
    fclose(fout);
    printf("Encoded %u Mode 1 sectors (%u data + %u postgap) -> %s\n", lba, lba - postgap, postgap, out_path);
    return 0;
}

int main(int argc, char **argv) {
    init_tables();
    if (argc >= 3 && strcmp(argv[1], "verify") == 0) {
        return cmd_verify(argv[2]);
    }
    if (argc >= 4 && strcmp(argv[1], "encode") == 0) {
        uint32_t postgap = (argc >= 5) ? (uint32_t)strtoul(argv[4], NULL, 10) : 150u;
        return cmd_encode(argv[2], argv[3], postgap);
    }
    fprintf(stderr, "Usage:\n  %s verify <track1.bin>\n  %s encode <in.iso> <out.bin> [postgap=150]\n", argv[0], argv[0]);
    return 1;
}
