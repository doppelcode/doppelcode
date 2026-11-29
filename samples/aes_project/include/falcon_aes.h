/* falcon_aes.h - AES-128 core for the Falcon secure radio link.
 * Confidential: Falcon Radio Systems internal API. */
#ifndef FALCON_AES_H
#define FALCON_AES_H

#include <stddef.h>
#include <stdint.h>

#define FALCON_BLOCK_SIZE   16
#define FALCON_KEY_SIZE     16
#define FALCON_ROUNDS       10

typedef struct FalconAesContext {
    uint8_t round_keys[(FALCON_ROUNDS + 1) * FALCON_BLOCK_SIZE];
    uint8_t chain_iv[FALCON_BLOCK_SIZE];
} FalconAesContext;

typedef enum FalconStatus {
    FALCON_OK = 0,
    FALCON_ERR_PARAM,
    FALCON_ERR_PADDING
} FalconStatus;

void falcon_aes_init(FalconAesContext *ctx, const uint8_t key[FALCON_KEY_SIZE],
                     const uint8_t iv[FALCON_BLOCK_SIZE]);
void falcon_encrypt_block(const FalconAesContext *ctx, uint8_t block[FALCON_BLOCK_SIZE]);
void falcon_decrypt_block(const FalconAesContext *ctx, uint8_t block[FALCON_BLOCK_SIZE]);

/* CBC with PKCS#7 padding. out_len receives the produced length. */
FalconStatus falcon_cbc_encrypt(FalconAesContext *ctx, const uint8_t *plain, size_t plain_len,
                                uint8_t *cipher, size_t cipher_cap, size_t *out_len);
FalconStatus falcon_cbc_decrypt(FalconAesContext *ctx, const uint8_t *cipher, size_t cipher_len,
                                uint8_t *plain, size_t *out_len);

#endif /* FALCON_AES_H */
