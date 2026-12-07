import React from 'react';
import { createRoot } from 'react-dom/client';
import Workspace from './Workspace.jsx';
import '../styles.css';
import '../chat.css';
import '../workspace.css';
import '../dashboard.css';
import '../dashboard-refinements.css';
import '../explorer-design.css';

createRoot(document.getElementById('root')).render(<React.StrictMode><Workspace /></React.StrictMode>);
