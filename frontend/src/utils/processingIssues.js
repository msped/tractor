// What went wrong in a run that still finished, from the API's
// `processing_issues`. The kinds and their details are in detection/issues.py.
// `canRetry` is whether processing the document again could help.
const PLAIN_TEXT = {
    over_page_limit: {
        message: 'This PDF is too long for its layout to be read, so its headings and tables are shown as plain text. Its text was still checked.',
        canRetry: false,
    },
    layout_failed: {
        message: "This PDF's layout couldn't be read, so its headings and tables are shown as plain text. Its text was still checked. Re-submit it to try again.",
        canRetry: true,
    },
    text_missing: {
        message: "Some text was missing from this PDF's layout, so its headings and tables are shown as plain text. Its text was still checked.",
        canRetry: false,
    },
};

const DESCRIPTIONS = {
    TRAINED_MODEL_NOT_LOADED: ({ used_instead: usedInstead }) => ({
        message: usedInstead
            ? `The active trained model couldn't be loaded, so the previous one (${usedInstead}) was used. Tell an administrator, then re-submit the document once it's fixed.`
            : "The trained model couldn't be loaded, so some Operational Data may not be suggested. Tell an administrator, then re-submit the document once it's fixed.",
        canRetry: true,
    }),
    CONTEXTUAL_AI_INCOMPLETE: ({ lost, total }) => {
        // No counts when the contextual AI failed outright.
        const missed = lost < total
            ? `The contextual AI didn't check ${lost} of this document's ${total} sections`
            : "The contextual AI didn't check this document";
        return {
            message: `${missed}, so some suggestions may be missing. Re-submit it to try again, or read it closely yourself.`,
            canRetry: true,
        };
    },
    PDF_READ_AS_TEXT: ({ reason }) => PLAIN_TEXT[reason],
};

/** A message for each of a document's processing issues, and whether re-submitting could help. */
export const describeProcessingIssues = (issues = []) => issues
    .map(({ kind, details }) => ({ kind, ...DESCRIPTIONS[kind]?.(details ?? {}) }))
    .filter(({ message }) => message);
