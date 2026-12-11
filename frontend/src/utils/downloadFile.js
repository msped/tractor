import apiClient from "@/api/apiClient";

function triggerAnchorDownload(href, filename) {
    const link = document.createElement("a");
    link.href = href;
    link.download = filename || "";
    document.body.appendChild(link);
    link.click();
    link.remove();
}

/**
 * The path and query of *url* if it is on this app's own origin, or null if
 * it points at another host. Root-relative URLs count as this origin.
 */
function sameOriginPath(url) {
    const parsed = new URL(url, window.location.origin);
    if (parsed.origin !== window.location.origin) {
        return null;
    }
    return parsed.pathname + parsed.search;
}

/**
 * Download a media file and save it via a temporary anchor element.
 *
 * The API gives every file as a `/media/...` path, whatever the storage
 * backend, served by an auth-protected backend view. So it is fetched as a
 * blob through the authenticated API client — a plain <a href> navigation
 * carries no Authorization header. The origin is compared rather than the
 * URL's form, so a full URL on this host is still fetched with the token.
 *
 * A URL on another host is refused: fetching it through apiClient would send
 * the sign-in token to that host.
 */
export async function downloadFile(url, filename) {
    const path = sameOriginPath(url);
    if (path === null) {
        throw new Error("Refusing to download a file from another host.");
    }

    const response = await apiClient.get(path, {
        // Host-root-relative (same origin): download paths like /media/... sit
        // outside /api, and the browser reaches them via nginx on this origin.
        baseURL: "",
        responseType: "blob",
    });
    const blobUrl = window.URL.createObjectURL(response.data);
    triggerAnchorDownload(
        blobUrl,
        filename || path.split("?")[0].split("/").pop() || "download"
    );
    // Defer revocation: Safari/older Firefox can start reading the blob URL
    // after the click task, and a same-tick revoke silently cancels the
    // download.
    setTimeout(() => window.URL.revokeObjectURL(blobUrl), 1000);
}
