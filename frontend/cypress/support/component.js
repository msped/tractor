// ***********************************************************
// This example support/component.js is processed and
// loaded automatically before your test files.
//
// This is a great place to put global configuration and
// behavior that modifies Cypress.
//
// You can change the location of this file or turn off
// automatically serving support files with the
// 'supportFile' configuration option.
//
// You can read more here:
// https://on.cypress.io/configuration
// ***********************************************************

// Import commands.js using ES2015 syntax:
import './commands'
import '@cypress/code-coverage/support'

import { mount } from 'cypress/react'
import toast from 'react-hot-toast'

// react-hot-toast keeps its toasts in one store for the whole spec file, and
// every test mounts a fresh <Toaster /> that shows them. Without this a toast
// from the previous test is still on screen: it covers buttons (Cypress waits
// up to 4s for an error toast to leave before clicking) and makes "toast X
// does not appear" checks wait for the old one to expire.
beforeEach(() => {
    toast.remove()
})

Cypress.Commands.add('mount', mount)

// Example use:
// cy.mount(<MyComponent />)
