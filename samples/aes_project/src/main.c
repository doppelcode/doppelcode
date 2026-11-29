/* main.c - Falcon link self-test: FIPS-197 vector + CBC round trip. */
#include <stdio.h>
#include <string.h>

#include "falcon_aes.h"

#ifndef FALCON_DEMO_MESSAGE
#define FALCON_DEMO_MESSAGE "Falcon telemetry frame #42: altitude=1200m"
#endif

static void print_hex(const char *label, const uint8_t *data, size_t len)
{
    size_t pos;
    printf("%-10s", label);
    for (pos = 0; pos < len; ++pos) {
        printf("%02x", data[pos]);
    }
    printf("\n");
}

/* FIPS-197 Appendix C.1 known-answer test. */
static int run_known_answer_test(void)
{
    static const uint8_t fips_key[FALCON_KEY_SIZE] = {
        0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
        0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f
    };
    static const uint8_t fips_plain[FALCON_BLOCK_SIZE] = {
        0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
        0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff
    };
    static const uint8_t fips_expected[FALCON_BLOCK_SIZE] = {
        0x69, 0xc4, 0xe0, 0xd8, 0x6a, 0x7b, 0x04, 0x30,
        0xd8, 0xcd, 0xb7, 0x80, 0x70, 0xb4, 0xc5, 0x5a
    };
    FalconAesContext ctx;
    uint8_t block[FALCON_BLOCK_SIZE];
    int encrypt_ok;
    int decrypt_ok;

    falcon_aes_init(&ctx, fips_key, NULL);
    memcpy(block, fips_plain, sizeof(block));
    falcon_encrypt_block(&ctx, block);
    print_hex("KAT enc:", block, sizeof(block));
    encrypt_ok = memcmp(block, fips_expected, sizeof(block)) == 0;
    falcon_decrypt_block(&ctx, block);
    decrypt_ok = memcmp(block, fips_plain, sizeof(block)) == 0;
    printf("KAT encrypt %s, decrypt %s\n", encrypt_ok ? "PASS" : "FAIL", decrypt_ok ? "PASS" : "FAIL");
    return encrypt_ok && decrypt_ok;
}

static int run_cbc_round_trip(void)
{
    static const uint8_t link_key[FALCON_KEY_SIZE] = "FalconLinkKey01";
    static const uint8_t link_iv[FALCON_BLOCK_SIZE] = "FalconInitVec01";
    const char *message = FALCON_DEMO_MESSAGE;
    size_t message_len = strlen(message);
    uint8_t cipher[128];
    uint8_t recovered[128];
    size_t cipher_len = 0;
    size_t recovered_len = 0;
    FalconAesContext ctx;
    FalconStatus status;

    falcon_aes_init(&ctx, link_key, link_iv);
    status = falcon_cbc_encrypt(&ctx, (const uint8_t *)message, message_len,
                                cipher, sizeof(cipher), &cipher_len);
    if (status != FALCON_OK) {
        printf("CBC encrypt error %d\n", (int)status);
        return 0;
    }
    print_hex("CBC enc:", cipher, cipher_len);
    status = falcon_cbc_decrypt(&ctx, cipher, cipher_len, recovered, &recovered_len);
    if (status != FALCON_OK) {
        printf("CBC decrypt error %d\n", (int)status);
        return 0;
    }
    printf("CBC dec:  %.*s\n", (int)recovered_len, (const char *)recovered);
    return recovered_len == message_len && memcmp(recovered, message, message_len) == 0;
}

int main(void)
{
    int kat_ok = run_known_answer_test();
    int cbc_ok = run_cbc_round_trip();
    printf("Self-test: %s\n", (kat_ok && cbc_ok) ? "ALL PASS" : "FAILED");
    return (kat_ok && cbc_ok) ? 0 : 1;
}
