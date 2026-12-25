/* Read and rebuild a local PSP data package with the original outer header. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "kirk_engine.h"
#include "amctrl.h"

static int mac(KirkState *kirk, int type, unsigned char *data, unsigned int size,
               unsigned char *key, unsigned char *digest, int verify) {
    MAC_KEY context;
    int result = sceDrmBBMacInit(&context, type);
    if (!result) result = sceDrmBBMacUpdate(kirk, &context, data, size);
    if (result) return result;
    if (verify) return sceDrmBBMacFinal2(kirk, &context, digest, key);
    result = sceDrmBBMacFinal(kirk, &context, digest, key);
    if (!result && type == 3) {
        unsigned char encoded[16];
        kirk4(encoded, digest, sizeof(encoded), 0x63);
        memcpy(digest, encoded, sizeof(encoded));
    }
    return result;
}

static int repack(KirkState *kirk, FILE *in, FILE *plain, FILE *out, long prefix,
                  PGD_DESC *pgd, unsigned char header[0x90]) {
    static unsigned char fixed_key[16] = {0xed,0xe2,0x5d,0x2d,0xbb,0xf8,0x12,0xe5,
                                         0x3c,0x5c,0x59,0x32,0xfa,0xe3,0xe2,0x43};
    if (fseek(plain, 0, SEEK_END)) return 1;
    long size = ftell(plain);
    if (size <= 0 || size > 0x40000000 || fseek(plain, 0, SEEK_SET) ||
        fseek(in, 0, SEEK_SET) || pgd->data_offset != 0x90) return 1;
    unsigned char outer[0x90];
    if (fread(outer, 1, prefix, in) != (size_t)prefix ||
        fwrite(outer, 1, prefix, out) != (size_t)prefix ||
        fwrite(header, 1, 0x90, out) != 0x90) return 1;

    unsigned int count = ((unsigned int)size + pgd->block_size - 1) / pgd->block_size;
    unsigned char *table = malloc(count * 16);
    if (!table) return 1;
    unsigned int remaining = (unsigned int)size;
    int status = 1;
    for (unsigned int i = 0; i < count; ++i) {
        unsigned int amount = remaining < pgd->block_size ? remaining : pgd->block_size;
        unsigned int padded = (amount + 15) & ~15u;
        memset(pgd->block_buf, 0, padded);
        if (fread(pgd->block_buf, 1, amount, plain) != amount) goto done;
        CIPHER_KEY cipher;
        if (sceDrmBBCipherInit(kirk, &cipher, pgd->cipher_type, 2, pgd->dkey, pgd->vkey,
                              (i * pgd->block_size) >> 4) ||
            sceDrmBBCipherUpdate(kirk, &cipher, pgd->block_buf, padded) ||
            sceDrmBBCipherFinal(&cipher) ||
            mac(kirk, pgd->mac_type, pgd->block_buf, padded, pgd->vkey, table + i * 16, 0) ||
            fwrite(pgd->block_buf, 1, padded, out) != padded) goto done;
        remaining -= amount;
    }
    unsigned int payload_size = (unsigned int)size;
    memcpy(header + 0x44, &payload_size, sizeof(payload_size));
    CIPHER_KEY description;
    if (fwrite(table, 16, count, out) != count ||
        sceDrmBBCipherInit(kirk, &description, pgd->cipher_type, 2, header + 0x10, pgd->vkey, 0) ||
        sceDrmBBCipherUpdate(kirk, &description, header + 0x30, 0x30) ||
        sceDrmBBCipherFinal(&description) ||
        mac(kirk, pgd->mac_type, table, count * 16, pgd->vkey, header + 0x60, 0) ||
        mac(kirk, pgd->mac_type, header, 0x70, pgd->vkey, header + 0x70, 0) ||
        mac(kirk, pgd->mac_type, header, 0x80, fixed_key, header + 0x80, 0) ||
        fseek(out, prefix, SEEK_SET) || fwrite(header, 1, 0x90, out) != 0x90 || fflush(out)) goto done;
    status = 0;
    printf("Packed %u bytes (%u blocks)\n", payload_size, count);
done:
    free(table);
    return status;
}

int wmain(int argc, wchar_t **argv) {
    int packing = argc == 5 && !wcscmp(argv[1], L"--pack");
    int verify = argc == 4 && !wcscmp(argv[1], L"--verify");
    if (!packing && !verify && argc != 3) {
        fputs("Usage: w_dlc_read_pgd.exe [--verify] source.EDAT output.bin\n"
              "       w_dlc_read_pgd.exe --pack source.EDAT input.bin output.EDAT\n", stderr);
        return 2;
    }
    FILE *in = _wfopen(argv[packing || verify ? 2 : 1], L"rb");
    FILE *plain = NULL;
    FILE *out = NULL;
    unsigned char *table = NULL;
    PGD_DESC *pgd = NULL;
    int status = 1;
    unsigned char header[0x90];
    if (!in || fread(header, 1, sizeof(header), in) != sizeof(header))
        goto done;
    long payload = 0;
    if (!memcmp(header, "\0PSPEDAT", 8)) {
        payload = header[0x0c] | (header[0x0d] << 8);
        if (payload != 0x90 || fseek(in, payload, SEEK_SET) ||
            fread(header, 1, sizeof(header), in) != sizeof(header))
            goto done;
    }
    if (memcmp(header, "\0PGD", 4) || fseek(in, 0, SEEK_END))
        goto done;
    long source_size = ftell(in);
    KirkState kirk = {0};
    if (kirk_init(&kirk))
        goto done;
    pgd = pgd_open(&kirk, header, 2, NULL);
    if (!pgd || pgd->data_offset < sizeof(header) ||
        (unsigned long long)payload + pgd->table_offset + (unsigned long long)pgd->block_nr * 16 >
            (unsigned long long)source_size)
        goto done;
    if (packing) {
        plain = _wfopen(argv[3], L"rb");
        if (!plain) goto done;
    }
    out = _wfopen(argv[argc - 1], L"wbx");
    if (!out) goto done;
    if (packing) {
        status = repack(&kirk, in, plain, out, payload, pgd, header);
        goto done;
    }
    if (verify) {
        unsigned int count = pgd->block_nr;
        table = malloc(count * 16);
        if (!table || fseek(in, payload + pgd->table_offset, SEEK_SET) ||
            fread(table, 16, count, in) != count ||
            mac(&kirk, pgd->mac_type, table, count * 16, pgd->vkey, header + 0x60, 1)) {
            fputs("PGD table checksum differs.\n", stderr);
            goto done;
        }
    }
    if (!out || fseek(in, payload + pgd->data_offset, SEEK_SET))
        goto done;
    unsigned int remaining = pgd->data_size;
    for (unsigned int i = 0; i < pgd->block_nr; ++i) {
        unsigned int size = remaining < pgd->block_size ? remaining : pgd->block_size;
        unsigned int aligned = (size + 15) & ~15u;
        memset(pgd->block_buf, 0, pgd->block_size);
        if (fread(pgd->block_buf, 1, aligned, in) != aligned) goto done;
        if (verify && mac(&kirk, pgd->mac_type, pgd->block_buf, aligned, pgd->vkey, table + i * 16, 1)) {
            fprintf(stderr, "PGD block %u checksum differs.\n", i);
            goto done;
        }
        if (pgd_decrypt_block(&kirk, pgd, i) != (int)pgd->block_size ||
            fwrite(pgd->block_buf, 1, size, out) != size)
            goto done;
        remaining -= size;
    }
    if (remaining || fflush(out))
        goto done;
    printf("Extracted %u bytes (PGD block %u)\n", pgd->data_size, pgd->block_size);
    status = 0;
done:
    if (out) {
        fclose(out);
        if (status) _wremove(argv[argc - 1]);
    }
    free(table);
    if (plain) fclose(plain);
    if (pgd) pgd_close(pgd);
    if (in) fclose(in);
    if (status) fputs("Could not read a matching PSP data package.\n", stderr);
    return status;
}
