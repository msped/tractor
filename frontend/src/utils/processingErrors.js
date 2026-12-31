// Why a document is in Error, from the API's `processing_error`. Shown on the
// case page and the Processing page, so both say the same thing.
export const PROCESSING_ERROR_MESSAGES = {
    timed_out: 'Processing took longer than the time limit. Re-submit to try again.',
    no_text: 'No text could be read from this file.',
    interrupted: 'Processing stopped before it finished. Re-submit to try again.',
    failed: 'Processing failed. Re-submit to try again.',
};
