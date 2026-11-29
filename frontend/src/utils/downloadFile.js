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
 * Media on this origin (`/media/...`, local storage) is served by an
 * auth-protected backend view, so it is fetched as a blob through the
 * authenticated API client — a plain <a href> navigation carries no
 * Authorization header. The API returns local media as a path, but the
 * origin is compared rather than the URL's form, so a full URL on this
 * host is still fetched with the token.
 *
 * URLs on another host (S3/Azure presigned URLs when MEDIA_STORAGE is a
 * cloud backend) carry their own auth in the query string; routing them
 * through apiClient would attach the Django JWT, which cloud storage rejects
 * (and would leak the token to the storage host). Those download natively.
 */
export async function downloadFile(url, filename) {
    const path = sameOriginPath(url);
    if (path === null) {
        triggerAnchorDownload(url, filename);
        return;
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
