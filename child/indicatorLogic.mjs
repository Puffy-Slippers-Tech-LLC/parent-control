/* Platform-neutral child-extension decisions.  Keep this module free of GNOME
 * imports so its time and state boundaries execute under Node as well as GJS. */

const BUSY_RETRY_DELAYS_MS = Object.freeze([100, 250, 500, 1000, 2000]);

export function remainingSeconds(endTime, currentTime) {
    return Math.ceil(endTime - currentTime);
}

// Preserve zero during the broker's lock window. An early revocation or
// pause returns to total time immediately, allowing for whole-second replies.
export function softAppDeadline(current, seconds, now) {
    if (seconds > 0) return now + seconds * 1_000_000;
    return current > now + 1_000_000 ? 0 : current;
}

export function timeUntilLock(total, softEnd, now) {
    const left = softEnd - now;
    return softEnd && left > -15_000_000
        ? {seconds: Math.max(0, Math.min(Math.ceil(left / 1_000_000), total)), softApp: true}
        : {seconds: total, softApp: false};
}

// The day can start later than 00:00 where clocks change at midnight. The margin
// covers whole-second clocks and the conversion to a monotonic deadline.
export function endsAtMidnight(endTime) {
    const day = seconds => new Date((endTime + seconds) * 1000).toDateString();
    return day(-2) !== day(2);
}

export function displayState({calculatedEnd, currentTime, locked, greeter}) {
    const remaining = remainingSeconds(calculatedEnd, currentTime);
    const visible = !locked && !greeter && remaining > 0;
    return {
        remaining,
        visible,
        shouldLock: !locked && !greeter && remaining <= 0,
        countdown: visible && remaining < 60,
        spinRequestIcon: visible && remaining <= 10,
        nextUpdateSeconds: 1,
    };
}

export function formatRemainingTime(remaining, compact, includeSeconds = false) {
    if (includeSeconds) {
        const seconds = Math.max(0, Math.ceil(remaining));
        return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
            .map(value => String(value).padStart(2, '0')).join(':');
    }
    if (remaining > 60) {
        const totalMinutes = Math.floor(remaining / 60);
        const hours = Math.floor(totalMinutes / 60);
        const minutes = totalMinutes % 60;
        if (compact)
            return hours > 0 ? `${hours}h` : `${minutes}m`;
        return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`;
    }
    return `${remaining}`;
}

export function busyRetryDelay(remoteErrorName, attempt) {
    if (!remoteErrorName?.endsWith('.Error.Busy'))
        return undefined;
    return BUSY_RETRY_DELAYS_MS[attempt];
}

export function canOpenRequest(hasProcess, openingRequest) {
    return !hasProcess && !openingRequest;
}

export function requestCompletionState() {
    return {requestActive: false, refreshEstimate: true};
}

export function shouldPrepareSession({preview, destroyed, pending, prepared, locked, greeter}) {
    return !preview && !destroyed && !pending && !prepared && !locked && !greeter;
}
