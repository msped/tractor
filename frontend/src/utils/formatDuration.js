/** A length of time as its two largest units: "45s", "3m 12s", "2h 5m", "1d 3h". */
export function formatDuration(milliseconds) {
    // Never negative: the browser's clock can be slightly behind the server's.
    const seconds = Math.max(0, Math.floor(milliseconds / 1000));
    if (seconds < 60) return `${seconds}s`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}h ${minutes % 60}m`;
    return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}
