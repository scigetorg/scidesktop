/*
 * Verify and enforce that an X server's SysV shared-memory framebuffer is
 * private to its owner.
 *
 * Stock Xvfb -shmem creates its framebuffer segment with mode 0777; our
 * bundled Xvfb is patched to create it with mode 0600 atomically. On hosts
 * where users share an IPC namespace (Apptainer on HPC nodes), anyone who
 * attached a world-accessible segment could read or write the desktop. This
 * helper sets every segment the given process created, and the caller owns,
 * to mode 0600 and requires that process to be the segment's only attachment.
 *
 * Usage: scidesktop-shm-private PID
 * Exit 0: at least one segment found, all private and unshared.
 * Exit 1: usage error or no segment found. Exit 2: a segment could not be
 * made private or was already attached by another process.
 */
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: %s PID\n", argv[0]);
        return 1;
    }
    char *end = NULL;
    long pid = strtol(argv[1], &end, 10);
    if (end == argv[1] || *end != '\0' || pid <= 0) {
        fprintf(stderr, "invalid PID: %s\n", argv[1]);
        return 1;
    }

    FILE *table = fopen("/proc/sysvipc/shm", "r");
    if (table == NULL) {
        perror("/proc/sysvipc/shm");
        return 1;
    }
    char line[512];
    if (fgets(line, sizeof line, table) == NULL) {
        fclose(table);
        return 1;
    }

    uid_t uid = getuid();
    int found = 0;
    int status = 0;
    while (fgets(line, sizeof line, table) != NULL) {
        long key, shmid, perms, cpid, lpid, nattch, owner;
        unsigned long size;
        /* key shmid perms size cpid lpid nattch uid ... */
        if (sscanf(line, "%ld %ld %lo %lu %ld %ld %ld %ld", &key, &shmid, &perms, &size,
                   &cpid, &lpid, &nattch, &owner) != 8) {
            continue;
        }
        if (cpid != pid || (uid_t)owner != uid) {
            continue;
        }
        if (shmid < 0 || shmid > INT_MAX) {
            fprintf(stderr, "invalid shmid %ld\n", shmid);
            status = 2;
            continue;
        }
        found = 1;
        struct shmid_ds ds;
        if (shmctl((int)shmid, IPC_STAT, &ds) != 0) {
            fprintf(stderr, "shmctl IPC_STAT %ld: %s\n", shmid, strerror(errno));
            status = 2;
            continue;
        }
        ds.shm_perm.mode = (ds.shm_perm.mode & ~0777) | 0600;
        if (shmctl((int)shmid, IPC_SET, &ds) != 0 || shmctl((int)shmid, IPC_STAT, &ds) != 0) {
            fprintf(stderr, "shmctl IPC_SET %ld: %s\n", shmid, strerror(errno));
            status = 2;
            continue;
        }
        if ((ds.shm_perm.mode & 0777) != 0600 || ds.shm_nattch != 1) {
            fprintf(stderr, "segment %ld has mode %o and %lu attachments; refusing it\n",
                    shmid, (unsigned)(ds.shm_perm.mode & 0777), (unsigned long)ds.shm_nattch);
            status = 2;
        }
    }
    fclose(table);
    if (!found) {
        fprintf(stderr, "no shared-memory segment created by PID %ld\n", pid);
        return 1;
    }
    return status;
}
