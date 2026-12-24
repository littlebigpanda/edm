import { createApp } from 'vue';
import App from './App.vue';
import './style.css';
import './workspace.css';
import {installRequestIds} from './request_id';
installRequestIds(globalThis.crypto);
createApp(App).mount('#app');
