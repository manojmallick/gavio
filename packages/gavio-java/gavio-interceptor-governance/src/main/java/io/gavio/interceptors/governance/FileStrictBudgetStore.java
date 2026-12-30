package io.gavio.interceptors.governance;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.function.DoubleConsumer;
import java.util.function.Function;

/**
 * Restart-safe strict-budget journal shared by SDKs using the same path on a
 * same-host local POSIX filesystem. A stale lock fails closed and needs manual
 * recovery after confirming its owner exited.
 */
public final class FileStrictBudgetStore implements StrictBudgetStore {
    private static final String MAGIC = "GAVIO-STRICT-BUDGET";
    private static final String VERSION = "1";
    private static final long DEFAULT_LOCK_TIMEOUT_MILLIS = 5_000;

    private final Path filePath;
    private final Path lockPath;
    private final long lockTimeoutMillis;
    private final DoubleConsumer lockWaitObserver;

    public FileStrictBudgetStore(Path filePath) {
        this(filePath, DEFAULT_LOCK_TIMEOUT_MILLIS, null);
    }

    public FileStrictBudgetStore(Path filePath, long lockTimeoutMillis) {
        this(filePath, lockTimeoutMillis, null);
    }

    /**
     * Creates a store with an optional lock-wait observer for diagnostics.
     * The observer receives elapsed microseconds after the lock is acquired.
     */
    public FileStrictBudgetStore(Path filePath, long lockTimeoutMillis, DoubleConsumer lockWaitObserver) {
        if (filePath == null) throw new IllegalArgumentException("filePath must not be null");
        if (lockTimeoutMillis < 1) throw new IllegalArgumentException("lockTimeoutMillis must be positive");
        this.filePath = filePath.toAbsolutePath().normalize();
        this.lockPath = Path.of(this.filePath.toString() + ".lock");
        this.lockTimeoutMillis = lockTimeoutMillis;
        this.lockWaitObserver = lockWaitObserver;
        Path parent = this.filePath.getParent();
        if (parent == null || !Files.isDirectory(parent)) {
            throw new IllegalArgumentException("parent directory for strict budget journal must exist");
        }
    }

    public Path filePath() {
        return filePath;
    }

    @Override
    public ReserveResult reserve(String reservationId, List<Limit> limits, String requestUpperBoundUsd) {
        return withStore(store -> {
            ReservationRecord before = store.reservation(reservationId);
            ReserveResult result = store.reserve(reservationId, limits, requestUpperBoundUsd);
            ReservationRecord after = store.reservation(reservationId);
            if (before == null && after != null) append(after);
            return result;
        });
    }

    @Override
    public boolean release(String reservationId) {
        return withStore(store -> {
            ReservationRecord before = store.reservation(reservationId);
            boolean released = store.release(reservationId);
            ReservationRecord after = store.reservation(reservationId);
            if (before != null && "reserved".equals(before.status())
                    && after != null && "released".equals(after.status())) {
                append(after);
            }
            return released;
        });
    }

    @Override
    public SettlementResult settle(String reservationId, String actualUsd) {
        return withStore(store -> {
            SettlementResult result = store.settle(reservationId, actualUsd);
            if (!result.replayed()) {
                ReservationRecord record = store.reservation(reservationId);
                if (record == null) throw new IllegalStateException("settled reservation disappeared");
                append(record);
            }
            return result;
        });
    }

    @Override
    public Totals totals(String scope) {
        return withStore(store -> store.totals(scope));
    }

    @Override
    public ReservationRecord reservation(String reservationId) {
        return withStore(store -> store.reservation(reservationId));
    }

    private <T> T withStore(Function<InMemoryStrictBudgetStore, T> operation) {
        return withLock(() -> operation.apply(restoreStore(readRecords())));
    }

    private <T> T withLock(java.util.function.Supplier<T> operation) {
        long waitStarted = System.nanoTime();
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(lockTimeoutMillis);
        while (true) {
            try {
                Files.createDirectory(lockPath,
                        PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rwx------")));
                break;
            } catch (FileAlreadyExistsException locked) {
                if (System.nanoTime() >= deadline) {
                    throw new IllegalStateException("strict budget journal lock timed out at " + lockPath
                            + "; verify no owner is active before removing a stale lock", locked);
                }
                try {
                    Thread.sleep(10);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException("interrupted while waiting for strict budget journal lock", interrupted);
                }
            } catch (IOException error) {
                throw new IllegalStateException("could not acquire strict budget journal lock at " + lockPath, error);
            }
        }
        try {
            if (lockWaitObserver != null) {
                lockWaitObserver.accept((System.nanoTime() - waitStarted) / 1_000.0);
            }
            return operation.get();
        } finally {
            try {
                Files.delete(lockPath);
            } catch (IOException error) {
                throw new IllegalStateException("could not release strict budget journal lock at " + lockPath, error);
            }
        }
    }

    private List<ReservationRecord> readRecords() {
        final byte[] data;
        try {
            data = Files.readAllBytes(filePath);
        } catch (NoSuchFileException missing) {
            return List.of();
        } catch (IOException error) {
            throw new IllegalStateException("could not read strict budget journal " + filePath, error);
        }
        if (data.length == 0) return List.of();
        int lastNewline = -1;
        for (int index = data.length - 1; index >= 0; index--) {
            if (data[index] == (byte) '\n') {
                lastNewline = index;
                break;
            }
        }
        if (lastNewline != data.length - 1) {
            try (FileChannel channel = FileChannel.open(filePath, StandardOpenOption.WRITE)) {
                channel.truncate(lastNewline + 1L);
                channel.force(true);
            } catch (IOException error) {
                throw new IllegalStateException("could not repair incomplete strict budget journal tail", error);
            }
        }
        if (lastNewline < 0) return List.of();
        String text = new String(data, 0, lastNewline + 1, StandardCharsets.UTF_8);
        String[] lines = text.substring(0, text.length() - 1).split("\n", -1);
        List<ReservationRecord> records = new ArrayList<>(lines.length);
        for (int index = 0; index < lines.length; index++) records.add(decodeRecord(lines[index], index + 1));
        return records;
    }

    private void append(ReservationRecord record) {
        byte[] line = (encodeRecord(record) + "\n").getBytes(StandardCharsets.UTF_8);
        try {
            try {
                Files.createFile(filePath,
                        PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
            } catch (FileAlreadyExistsException exists) {
                // The caller already owns the directory lock, so the existing file is stable.
            }
            try (FileChannel channel = FileChannel.open(
                    filePath, StandardOpenOption.WRITE, StandardOpenOption.APPEND)) {
                ByteBuffer buffer = ByteBuffer.wrap(line);
                while (buffer.hasRemaining()) {
                    if (channel.write(buffer) <= 0) throw new IOException("journal append made no progress");
                }
                channel.force(true);
            }
        } catch (IOException error) {
            throw new IllegalStateException("could not append strict budget journal " + filePath, error);
        }
    }

    private static InMemoryStrictBudgetStore restoreStore(List<ReservationRecord> records) {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        for (ReservationRecord record : records) {
            ReservationRecord before = store.reservation(record.reservationId());
            if (before == null) {
                if (!"reserved".equals(record.status()) && !"denied".equals(record.status())) {
                    throw new IllegalStateException("invalid first journal state " + record.status()
                            + " for " + record.reservationId());
                }
                ReserveResult result = store.reserve(
                        record.reservationId(), record.scopes(), record.requestUpperBoundUsd());
                if (!record.equals(store.reservation(record.reservationId()))
                        || ("reserved".equals(record.status()) && !result.accepted())
                        || ("denied".equals(record.status())
                                && (result.accepted() || !"cap_exceeded".equals(result.reason())))) {
                    throw new IllegalStateException("strict budget journal admission replay failed for "
                            + record.reservationId());
                }
                continue;
            }
            if (!"reserved".equals(before.status())
                    || !before.requestUpperBoundUsd().equals(record.requestUpperBoundUsd())
                    || !before.scopes().equals(record.scopes())) {
                throw new IllegalStateException("invalid strict budget journal transition for "
                        + record.reservationId());
            }
            if ("released".equals(record.status())) {
                store.release(record.reservationId());
            } else if ("settled".equals(record.status()) || "breached".equals(record.status())) {
                if (record.actualUsd() == null) {
                    throw new IllegalStateException("missing actual USD in terminal journal record "
                            + record.reservationId());
                }
                store.settle(record.reservationId(), record.actualUsd());
            } else {
                throw new IllegalStateException("invalid strict budget journal transition " + record.status()
                        + " for " + record.reservationId());
            }
            if (!record.equals(store.reservation(record.reservationId()))) {
                throw new IllegalStateException("strict budget journal replay differs for " + record.reservationId());
            }
        }
        return store;
    }

    static String encodeRecord(ReservationRecord record) {
        List<String> fields = new ArrayList<>();
        fields.add(MAGIC);
        fields.add(VERSION);
        fields.add(record.status());
        fields.add(encodeText(record.reservationId()));
        fields.add(record.requestUpperBoundUsd());
        fields.add(record.actualUsd() == null ? "-" : record.actualUsd());
        fields.add(record.reason() == null ? "-" : encodeText(record.reason()));
        fields.add(Integer.toString(record.scopes().size()));
        for (Limit scope : record.scopes()) {
            fields.add(encodeText(scope.scope()));
            fields.add(scope.capUsd());
        }
        return String.join("\t", fields);
    }

    private static ReservationRecord decodeRecord(String line, int lineNumber) {
        String[] fields = line.split("\t", -1);
        final int count;
        try {
            count = Integer.parseInt(fields[7]);
        } catch (RuntimeException error) {
            throw new IllegalStateException("invalid strict budget journal record at line " + lineNumber, error);
        }
        if (fields.length != 8 + count * 2 || !MAGIC.equals(fields[0]) || !VERSION.equals(fields[1]) || count < 0) {
            throw new IllegalStateException("invalid strict budget journal record at line " + lineNumber);
        }
        String status = fields[2];
        if (!List.of("reserved", "settled", "breached", "released", "denied").contains(status)) {
            throw new IllegalStateException("invalid strict budget journal status at line " + lineNumber);
        }
        String upper = fields[4];
        validateJournalUsd(upper, lineNumber);
        String actual = "-".equals(fields[5]) ? null : fields[5];
        if (actual != null) validateJournalUsd(actual, lineNumber);
        List<Limit> scopes = new ArrayList<>(count);
        for (int index = 0; index < count; index++) {
            String scope = decodeText(fields[8 + index * 2], lineNumber);
            String cap = fields[9 + index * 2];
            validateJournalUsd(cap, lineNumber);
            scopes.add(new Limit(scope, cap));
        }
        String reason = "-".equals(fields[6]) ? null : decodeText(fields[6], lineNumber);
        return new ReservationRecord(decodeText(fields[3], lineNumber), status, upper, actual, List.copyOf(scopes), reason);
    }

    private static String encodeText(String value) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    private static String decodeText(String value, int lineNumber) {
        try {
            String decoded = new String(Base64.getUrlDecoder().decode(value), StandardCharsets.UTF_8);
            if (!encodeText(decoded).equals(value)) throw new IllegalArgumentException("non-canonical base64url");
            return decoded;
        } catch (IllegalArgumentException error) {
            throw new IllegalStateException("invalid encoded text at strict budget journal line " + lineNumber, error);
        }
    }

    private static void validateJournalUsd(String value, int lineNumber) {
        try {
            InMemoryStrictBudgetStore.parseUsd(value, "journalUsd");
        } catch (RuntimeException error) {
            throw new IllegalStateException("invalid USD amount at strict budget journal line " + lineNumber, error);
        }
    }
}
