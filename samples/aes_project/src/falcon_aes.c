/* falcon_aes.c - AES-128 implementation (FIPS-197) for the Falcon radio link. */
#include "falcon_aes.h"

#include <string.h>

static uint8_t g_sbox[256];
static uint8_t g_inv_sbox[256];
static int g_tables_ready = 0;

static const uint8_t k_rcon[FALCON_ROUNDS] = {
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36
};

/* Multiply by x in GF(2^8). */
static uint8_t gf_xtime(uint8_t value)
{
    return (uint8_t)((value << 1) ^ ((value & 0x80) ? 0x1b : 0x00));
}

static uint8_t gf_mul(uint8_t lhs, uint8_t rhs)
{
    uint8_t product = 0;
    while (rhs) {
        if (rhs & 1) {
            product ^= lhs;
        }
        lhs = gf_xtime(lhs);
        rhs >>= 1;
    }
    return product;
}

/* Build S-box from multiplicative inverse + affine transform (avoids a 256-entry table). */
static void falcon_build_tables(void)
{
    int idx;
    if (g_tables_ready) {
        return;
    }
    for (idx = 0; idx < 256; ++idx) {
        uint8_t inverse = 0;
        uint8_t sbox_value;
        int cand;
        if (idx != 0) {
            for (cand = 1; cand < 256; ++cand) {
                if (gf_mul((uint8_t)idx, (uint8_t)cand) == 1) {
                    inverse = (uint8_t)cand;
                    break;
                }
            }
        }
        sbox_value = inverse;
        sbox_value ^= (uint8_t)((inverse << 1) | (inverse >> 7));
        sbox_value ^= (uint8_t)((inverse << 2) | (inverse >> 6));
        sbox_value ^= (uint8_t)((inverse << 3) | (inverse >> 5));
        sbox_value ^= (uint8_t)((inverse << 4) | (inverse >> 4));
        sbox_value ^= 0x63;
        g_sbox[idx] = sbox_value;
        g_inv_sbox[sbox_value] = (uint8_t)idx;
    }
    g_tables_ready = 1;
}

static void falcon_expand_key(FalconAesContext *ctx, const uint8_t key[FALCON_KEY_SIZE])
{
    uint8_t *words = ctx->round_keys;
    uint8_t temp[4];
    int word_idx;

    memcpy(words, key, FALCON_KEY_SIZE);
    for (word_idx = 4; word_idx < 4 * (FALCON_ROUNDS + 1); ++word_idx) {
        memcpy(temp, &words[(word_idx - 1) * 4], 4);
        if (word_idx % 4 == 0) {
            uint8_t first = temp[0];
            temp[0] = (uint8_t)(g_sbox[temp[1]] ^ k_rcon[word_idx / 4 - 1]);
            temp[1] = g_sbox[temp[2]];
            temp[2] = g_sbox[temp[3]];
            temp[3] = g_sbox[first];
        }
        words[word_idx * 4 + 0] = (uint8_t)(words[(word_idx - 4) * 4 + 0] ^ temp[0]);
        words[word_idx * 4 + 1] = (uint8_t)(words[(word_idx - 4) * 4 + 1] ^ temp[1]);
        words[word_idx * 4 + 2] = (uint8_t)(words[(word_idx - 4) * 4 + 2] ^ temp[2]);
        words[word_idx * 4 + 3] = (uint8_t)(words[(word_idx - 4) * 4 + 3] ^ temp[3]);
    }
}

static void add_round_key(uint8_t state[16], const uint8_t *round_key)
{
    int pos;
    for (pos = 0; pos < 16; ++pos) {
        state[pos] ^= round_key[pos];
    }
}

static void sub_bytes(uint8_t state[16], const uint8_t *table)
{
    int pos;
    for (pos = 0; pos < 16; ++pos) {
        state[pos] = table[state[pos]];
    }
}

/* State is column-major: state[col * 4 + row]. */
static void shift_rows(uint8_t state[16], int inverse)
{
    uint8_t copy[16];
    int row, col;
    memcpy(copy, state, 16);
    for (row = 1; row < 4; ++row) {
        for (col = 0; col < 4; ++col) {
            int src_col = inverse ? (col - row + 4) % 4 : (col + row) % 4;
            state[col * 4 + row] = copy[src_col * 4 + row];
        }
    }
}

static void mix_columns(uint8_t state[16], int inverse)
{
    int col;
    for (col = 0; col < 4; ++col) {
        uint8_t *column = &state[col * 4];
        uint8_t a0 = column[0], a1 = column[1], a2 = column[2], a3 = column[3];
        if (!inverse) {
            column[0] = (uint8_t)(gf_mul(a0, 2) ^ gf_mul(a1, 3) ^ a2 ^ a3);
            column[1] = (uint8_t)(a0 ^ gf_mul(a1, 2) ^ gf_mul(a2, 3) ^ a3);
            column[2] = (uint8_t)(a0 ^ a1 ^ gf_mul(a2, 2) ^ gf_mul(a3, 3));
            column[3] = (uint8_t)(gf_mul(a0, 3) ^ a1 ^ a2 ^ gf_mul(a3, 2));
        } else {
            column[0] = (uint8_t)(gf_mul(a0, 14) ^ gf_mul(a1, 11) ^ gf_mul(a2, 13) ^ gf_mul(a3, 9));
            column[1] = (uint8_t)(gf_mul(a0, 9) ^ gf_mul(a1, 14) ^ gf_mul(a2, 11) ^ gf_mul(a3, 13));
            column[2] = (uint8_t)(gf_mul(a0, 13) ^ gf_mul(a1, 9) ^ gf_mul(a2, 14) ^ gf_mul(a3, 11));
            column[3] = (uint8_t)(gf_mul(a0, 11) ^ gf_mul(a1, 13) ^ gf_mul(a2, 9) ^ gf_mul(a3, 14));
        }
    }
}

void falcon_aes_init(FalconAesContext *ctx, const uint8_t key[FALCON_KEY_SIZE],
                     const uint8_t iv[FALCON_BLOCK_SIZE])
{
    falcon_build_tables();
    falcon_expand_key(ctx, key);
    if (iv) {
        memcpy(ctx->chain_iv, iv, FALCON_BLOCK_SIZE);
    } else {
        memset(ctx->chain_iv, 0, FALCON_BLOCK_SIZE);
    }
}

void falcon_encrypt_block(const FalconAesContext *ctx, uint8_t block[FALCON_BLOCK_SIZE])
{
    int round;
    add_round_key(block, ctx->round_keys);
    for (round = 1; round <= FALCON_ROUNDS; ++round) {
        sub_bytes(block, g_sbox);
        shift_rows(block, 0);
        if (round != FALCON_ROUNDS) {
            mix_columns(block, 0);
        }
        add_round_key(block, ctx->round_keys + round * FALCON_BLOCK_SIZE);
    }
}

void falcon_decrypt_block(const FalconAesContext *ctx, uint8_t block[FALCON_BLOCK_SIZE])
{
    int round;
    add_round_key(block, ctx->round_keys + FALCON_ROUNDS * FALCON_BLOCK_SIZE);
    for (round = FALCON_ROUNDS - 1; round >= 0; --round) {
        shift_rows(block, 1);
        sub_bytes(block, g_inv_sbox);
        add_round_key(block, ctx->round_keys + round * FALCON_BLOCK_SIZE);
        if (round != 0) {
            mix_columns(block, 1);
        }
    }
}

FalconStatus falcon_cbc_encrypt(FalconAesContext *ctx, const uint8_t *plain, size_t plain_len,
                                uint8_t *cipher, size_t cipher_cap, size_t *out_len)
{
    size_t pad = FALCON_BLOCK_SIZE - (plain_len % FALCON_BLOCK_SIZE);
    size_t total = plain_len + pad;
    size_t offset;
    uint8_t chain[FALCON_BLOCK_SIZE];

    if (!ctx || (!plain && plain_len) || !cipher || !out_len || cipher_cap < total) {
        return FALCON_ERR_PARAM;
    }
    memcpy(chain, ctx->chain_iv, FALCON_BLOCK_SIZE);
    for (offset = 0; offset < total; offset += FALCON_BLOCK_SIZE) {
        uint8_t block[FALCON_BLOCK_SIZE];
        size_t pos;
        for (pos = 0; pos < FALCON_BLOCK_SIZE; ++pos) {
            size_t src = offset + pos;
            uint8_t byte = (src < plain_len) ? plain[src] : (uint8_t)pad;
            block[pos] = (uint8_t)(byte ^ chain[pos]);
        }
        falcon_encrypt_block(ctx, block);
        memcpy(cipher + offset, block, FALCON_BLOCK_SIZE);
        memcpy(chain, block, FALCON_BLOCK_SIZE);
    }
    *out_len = total;
    return FALCON_OK;
}

FalconStatus falcon_cbc_decrypt(FalconAesContext *ctx, const uint8_t *cipher, size_t cipher_len,
                                uint8_t *plain, size_t *out_len)
{
    size_t offset;
    size_t pad;
    size_t pos;
    uint8_t chain[FALCON_BLOCK_SIZE];

    if (!ctx || !cipher || !plain || !out_len || cipher_len == 0 ||
        cipher_len % FALCON_BLOCK_SIZE != 0) {
        return FALCON_ERR_PARAM;
    }
    memcpy(chain, ctx->chain_iv, FALCON_BLOCK_SIZE);
    for (offset = 0; offset < cipher_len; offset += FALCON_BLOCK_SIZE) {
        uint8_t block[FALCON_BLOCK_SIZE];
        memcpy(block, cipher + offset, FALCON_BLOCK_SIZE);
        falcon_decrypt_block(ctx, block);
        for (pos = 0; pos < FALCON_BLOCK_SIZE; ++pos) {
            plain[offset + pos] = (uint8_t)(block[pos] ^ chain[pos]);
        }
        memcpy(chain, cipher + offset, FALCON_BLOCK_SIZE);
    }
    pad = plain[cipher_len - 1];
    if (pad == 0 || pad > FALCON_BLOCK_SIZE) {
        return FALCON_ERR_PADDING;
    }
    for (pos = cipher_len - pad; pos < cipher_len; ++pos) {
        if (plain[pos] != pad) {
            return FALCON_ERR_PADDING;
        }
    }
    *out_len = cipher_len - pad;
    return FALCON_OK;
}
