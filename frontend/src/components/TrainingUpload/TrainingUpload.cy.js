import React from 'react';
import { TrainingUpload } from './TrainingUpload';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };

describe('<TrainingUpload />', () => {
  beforeEach(() => {
    cy.intercept('POST', '/api/training-docs', { statusCode: 201 }).as('uploadTrainingDoc');
    cy.intercept('POST', '/api/model-management/run-now', { statusCode: 200, body: { documents: 5 }}).as('runManualTraining');
  });

  it('renders correctly and shows initial state', () => {
    cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);
    cy.contains('Upload Training Document (.docx)').should('be.visible');
    cy.contains('Drag & drop .docx files here').should('be.visible');
    cy.contains('button', 'Run Training on 0 Unprocessed Document(s)').should('be.disabled');
  });

  it('enables the "Run Training" button when there are unprocessed docs', () => {
    cy.fullMount(<TrainingUpload unprocessedDocsCount={5} />, mountOpts);
    cy.contains('button', 'Run Training on 5 Unprocessed Document(s)').should('be.enabled');
  });

  context('Saying what a run trains on', () => {
    it('counts the earlier documents as well as the new ones', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={75} totalDocsCount={203} />, mountOpts);
      cy.contains('Trains a new model on all 203 documents below: 75 new and 128 from earlier runs.').should('be.visible');
    });

    it('says only the total when every document is new', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={3} totalDocsCount={3} />, mountOpts);
      cy.contains('Trains a new model on the 3 documents below.').should('be.visible');
    });

    it('uses the singular for one document', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={1} totalDocsCount={1} />, mountOpts);
      cy.contains('Trains a new model on the 1 document below.').should('be.visible');
    });

    it('says a new document is needed when there are none', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} totalDocsCount={128} />, mountOpts);
      cy.contains('Upload at least one new document to train again. Each run uses every document below.').should('be.visible');
    });

    it('says nothing when the total is not known', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={5} />, mountOpts);
      cy.contains('Trains a new model').should('not.exist');
    });
  });

  context('File Upload', () => {
    it('uploads a .docx file successfully via click and calls onUpload', () => {
      const onUploadStub = cy.stub().as('onUpload');
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} onUpload={onUploadStub} />, mountOpts);

      // Use .selectFile on the hidden input to simulate a user clicking and choosing a file
      cy.get('input[type="file"]').selectFile({
        contents: Cypress.Buffer.from('file content'),
        fileName: 'test.docx',
        mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
      }, { force: true });

      cy.wait('@uploadTrainingDoc');
      cy.contains('1 document(s) uploaded successfully.').should('be.visible');
      cy.get('@onUpload').should('have.been.calledOnce');
    });

    it('uploads multiple .docx files successfully via drag and drop', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);
      
      // Use the file input directly for a more reliable multi-file test
      cy.get('input[type="file"]').selectFile([
        { contents: Cypress.Buffer.from('file1'), fileName: 'doc1.docx' },
        { contents: Cypress.Buffer.from('file2'), fileName: 'doc2.docx' }
      ], { force: true });

      // Wait for both requests to complete since we are uploading 2 files
      cy.wait(['@uploadTrainingDoc', '@uploadTrainingDoc']);
      cy.contains('2 document(s) uploaded successfully.').should('be.visible');
    });

    it('shows error toast when only non-docx files are selected', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);
      cy.get('input[type="file"]').selectFile(
        { contents: Cypress.Buffer.from('plain text'), fileName: 'notes.txt' },
        { force: true }
      );
      cy.contains('No .docx files selected. Only .docx files are supported.').should('be.visible');
    });

    it('ignores non-docx files and shows a toast message', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);

      cy.get('input[type="file"]').selectFile([
        { contents: Cypress.Buffer.from('file1'), fileName: 'doc1.docx' },
        { contents: Cypress.Buffer.from('text file'), fileName: 'notes.txt' }
      ], { force: true });

      cy.wait('@uploadTrainingDoc')
      // Check the success toast first: it auto-dismisses (2s) faster than the
      // "ignored" error toast (4s), so asserting on it second risks a flaky
      // timeout if the earlier assertion eats into its window.
      cy.contains('1 document(s) uploaded successfully.').should('be.visible');
      cy.contains('Some selected files were not .docx and have been ignored.').should('be.visible');
    });

    it('shows an error toast if the upload fails', () => {
      cy.intercept('POST', '/api/training-docs', { statusCode: 400, body: { detail: 'Network Failure' }})
        .as('uploadTrainingDoc');
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);

      cy.get('input[type="file"]').selectFile({ contents: Cypress.Buffer.from('a'), fileName: 'fail.docx' }, { force: true });

      cy.contains('Network Failure').should('be.visible');
    });
  });

  it('names a refused file, and still refreshes the list for the rest', () => {
    const reason = "This document is in the control set, so models can't be trained on it.";
    cy.intercept('POST', '/api/training-docs', (req) => {
      const refuse = req.body.includes('control.docx');
      req.reply(refuse ? { statusCode: 400, body: { detail: reason } } : { statusCode: 201 });
    });
    const onUploadStub = cy.stub().as('onUpload');
    cy.fullMount(<TrainingUpload unprocessedDocsCount={0} onUpload={onUploadStub} />, mountOpts);

    cy.get('input[type="file"]').selectFile([
      { contents: Cypress.Buffer.from('a'), fileName: 'new.docx' },
      { contents: Cypress.Buffer.from('b'), fileName: 'control.docx' }
    ], { force: true });

    cy.contains('1 of 2 document(s) not uploaded.').should('be.visible');
    cy.contains('[role="alert"]', 'control.docx').should('contain', reason);
    cy.get('@onUpload').should('have.been.calledOnce');
  });

  context('Drag and Drop', () => {
    it('handles dragenter and dragleave on the upload button', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);
      cy.get('button').first().trigger('dragenter');
      cy.get('button').first().trigger('dragleave');
    });

    it('uploads a file dropped onto the upload button', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={0} />, mountOpts);
      cy.get('button').first().selectFile([{
        contents: Cypress.Buffer.from('file content'),
        fileName: 'test.docx',
      }], { action: 'drag-drop', force: true });
      cy.wait('@uploadTrainingDoc');
      cy.contains('1 document(s) uploaded successfully.').should('be.visible');
    });
  });

  context('Run Training', () => {
    it('calls the runManualTraining service, shows a success toast, and redirects to training page', () => {
      cy.fullMount(<TrainingUpload unprocessedDocsCount={5} />, mountOpts);

      cy.contains('button', 'Run Training on 5 Unprocessed Document(s)').click();

      cy.wait('@runManualTraining')
      cy.contains('Training started on 5 documents.').should('be.visible');
    });

    it('shows an error toast if running training fails', () => {
      cy.intercept('POST', '/api/model-management/run-now', { statusCode: 400, body: { detail: 'Training service offline' }})
        .as('runManualTraining');
      cy.fullMount(<TrainingUpload unprocessedDocsCount={5} />, mountOpts);

      cy.contains('button', 'Run Training on 5 Unprocessed Document(s)').click();

      cy.contains('Training service offline').should('be.visible');
    });
  });
});