// What went wrong in a run that still finished, from the API's
// `processing_issues`. The kinds and their details are in detection/issues.py.
const MESSAGES = {
    TRAINED_MODEL_NOT_LOADED: ({ used_instead: usedInstead }) => (
        usedInstead
            ? `The active trained model couldn't be loaded, so the previous one (${usedInstead}) was used. Tell an administrator, then re-submit the document once it's fixed.`
            : "The trained model couldn't be loaded, so some Operational Data may not be suggested. Tell an administrator, then re-submit the document once it's fixed."
    ),
};

/** A message for each of a document's processing issues. */
export const describeProcessingIssues = (issues = []) => issues
    .filter(({ kind }) => MESSAGES[kind])
    .map(({ kind, details }) => ({ kind, message: MESSAGES[kind](details ?? {}) }));
