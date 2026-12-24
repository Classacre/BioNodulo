// The doiFlow strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The doiFlow strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  doiFlow: {
    analyzing: 'Analysing paper…',
    building: 'Building workflow…',
    doneMessage: 'Review unmatched steps, inputs, and parameters before running.',
    doneTitle: 'Workflow draft built',
    errorGeneric: 'We could not build a workflow from this paper.',
    errorHint: 'You can try another DOI, or upload the PDF if you have it.',
    errorNetwork: 'We could not reach the paper analysis service. Check your connection and try again.',
    errorNotFound: 'We could not find a paper for this DOI.',
    errorNote: 'This DOI could not be turned into a workflow automatically.\n\nTry another paper, or open the DOI link again and upload the PDF when asked.',
    errorNoteTitle: 'Analysis failed',
    errorQuota: 'Too many paper analyses right now. Wait a moment and try again.',
    noMatchedToolsMessage: 'The suggested steps are notes. Map them to installed tools before running.',
    noMatchedToolsTitle: 'Paper analysed; no registered tools matched',
    noWorkflowNote: 'The AI could not derive a reproducible pipeline from this paper, so no workflow was built.',
    noWorkflowTitle: 'No workflow could be derived from this paper',
    notBioNote: 'The AI read this paper and concluded it is not about computational biology or bioinformatics methods, so no workflow was built.',
    notBioTitle: 'This paper does not look bioinformatics-related',
    pdfTooLarge: 'PDF is too large (maximum 4 MB).',
    saveFailedHint: 'Keep this tab open and retry saving before you leave.',
    saveFailedTitle: 'Workflow built, but saving failed',
    stepAdding: 'Adding',
    stepAnalyze: 'Analysing the paper with AI…',
    stepAnalyzeUpload: 'Analysing the uploaded PDF…',
    stepModel: 'Model analysing methods',
    stepNeedPdf: 'Full text is closed-access — waiting for the PDF…',
    stepPlan: 'Planning the pipeline…',
    stepRead: 'Reading the paper text…',
    stepResolve: 'Resolving the DOI…',
    stepSaving: 'Saving workflow…',
    stepStart: 'Opening the paper link…',
    stepWiring: 'Connecting the nodes…',
    summaryNoteTitle: 'Paper summary',
    tabAnalysing: 'Analysing paper…',
    tabCancelled: 'Paper analysis cancelled',
    uploadTimeoutHint: 'The PDF analysis timed out. Please try uploading it again.',
  },
});
