package io.gavio;

import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicBoolean;

/** Thread-safe cancellation signal for provider requests. */
public final class CancellationToken {

    private final AtomicBoolean cancelled = new AtomicBoolean();
    private final CopyOnWriteArrayList<Runnable> listeners = new CopyOnWriteArrayList<>();

    /** Request cancellation. Repeated calls are harmless. */
    public void cancel() {
        if (!cancelled.compareAndSet(false, true)) return;
        for (Runnable listener : listeners) listener.run();
        listeners.clear();
    }

    /** Whether cancellation has been requested. */
    public boolean isCancelled() {
        return cancelled.get();
    }

    /** Register a best-effort cancellation action and return a deregistration handle. */
    public AutoCloseable onCancel(Runnable action) {
        if (cancelled.get()) {
            action.run();
            return () -> {};
        }
        listeners.add(action);
        if (cancelled.get() && listeners.remove(action)) action.run();
        return () -> listeners.remove(action);
    }
}
