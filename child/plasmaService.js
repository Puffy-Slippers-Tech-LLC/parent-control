import {runPanel} from './plasmaPanel.js';
import {recordChildFailure} from './errorHandler.js';

try {
    runPanel();
} catch (error) {
    recordChildFailure(error, 'startup');
    throw new Error('Child panel unavailable');
}
