<script lang="ts">
  import { sessionStore } from '$lib/state/session.svelte';
  import { onMount } from 'svelte';
  import Sidebar from './lib/components/Sidebar.svelte';
  import ChatInterface from '$lib/components/ChatInterface.svelte';
  import ThemeToggle from './lib/components/ThemeToggle.svelte';
  import AdminReviewPanel from '$lib/components/AdminReviewPanel.svelte';
  import MarketplaceBrowser from '$lib/components/MarketplaceBrowser.svelte';
  import SubmissionsPage from '$lib/components/SubmissionsPage.svelte';
  import ConstitutionsMenu from '$lib/components/ConstitutionsMenu.svelte';
  import SimilarConstitutions from '$lib/components/SimilarConstitutions.svelte';
  import './lib/styles/theme.css';
  import './lib/styles/dark-theme.css';

  let currentRoute = $state(typeof window !== 'undefined' ? window.location.pathname : '/');
  let showSidebar = $derived(currentRoute !== '/');

  function navigateHome() {
    history.pushState(null, '', '/');
    currentRoute = '/';
  }

  onMount(() => {
    const handleRouteChange = () => {
      currentRoute = window.location.pathname;
    };

    const handleDocumentClick = (e: MouseEvent) => {
      const target = e.target instanceof Element ? e.target.closest('a') : null;
      const href = target?.getAttribute('href');
      if (target && href && href.startsWith('/')) {
        e.preventDefault();
        history.pushState(null, '', href);
        currentRoute = href;
      }
    };

    window.addEventListener('popstate', handleRouteChange);
    document.addEventListener('click', handleDocumentClick);

    if (sessionStore.activeSessionId === null) {
      const sessionIds = Object.keys(sessionStore.uiSessions);
      if (sessionIds.length > 0) {
        sessionStore.setActiveSessionId(sessionIds[0]);
      } else {
        sessionStore.createNewSession();
      }
    }

    return () => {
      window.removeEventListener('popstate', handleRouteChange);
      document.removeEventListener('click', handleDocumentClick);
    };
  });
</script>

<main class="app-layout" class:menu-active={currentRoute === '/'}>
  {#if currentRoute !== '/'}
    <div class="app-header">
      <h1 class="app-title-heading">
        <button type="button" class="app-title" onclick={navigateHome}>
          <span class="logo-text">Constitutions</span>
          <span class="subtitle">MCP</span>
        </button>
      </h1>
      <div class="navigation-indicator">
        <span class="current-route">
          {currentRoute.slice(1).charAt(0).toUpperCase() + currentRoute.slice(2)}
        </span>
      </div>
      <div class="theme-toggle-container">
        <ThemeToggle />
      </div>
    </div>
  {/if}

  <div class="app-content" class:full-height={currentRoute === '/'}>
    {#if showSidebar}
      <Sidebar {currentRoute} />
    {/if}

    {#if currentRoute === '/'}
      <ConstitutionsMenu />
    {:else if currentRoute.startsWith('/admin/review')}
      <AdminReviewPanel />
    {:else if currentRoute.startsWith('/marketplace') || currentRoute.startsWith('/fork')}
      <MarketplaceBrowser />
    {:else if currentRoute.startsWith('/submissions') || currentRoute.startsWith('/submit')}
      <SubmissionsPage />
    {:else if currentRoute.startsWith('/similar')}
      <SimilarConstitutions />
    {:else}
      <ChatInterface />
    {/if}
  </div>
</main>

<style>
  .app-layout {
    display: flex;
    flex-direction: column;
    height: 100%;
    width: 100%;
    position: absolute;
    inset: 0;
    overflow: hidden;
    background-color: var(--bg-primary);
  }

  .app-layout.menu-active {
    background-color: #0F1520;
  }

  .app-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 16px;
    background-color: var(--bg-elevated);
    border-bottom: 1px solid var(--input-border);
    height: 50px;
    flex-shrink: 0;
  }

  .app-content {
    display: flex;
    flex: 1;
    overflow: hidden;
  }

  .full-height {
    height: 100vh;
  }

  .app-title-heading {
    margin: 0;
    font-size: 1em;
  }

  .app-title {
    margin: 0;
    padding: 0;
    background: none;
    border: none;
    display: flex;
    align-items: center;
    font-size: 1em;
    font-family: inherit;
    cursor: pointer;
  }

  .logo-text {
    background: linear-gradient(135deg, var(--primary-light), var(--secondary, var(--primary-light)));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
    font-size: 1em;
    font-weight: bold;
  }

  .subtitle {
    margin-left: 8px;
    font-size: 0.9em;
    color: var(--text-secondary);
    font-weight: normal;
  }

  .navigation-indicator {
    display: flex;
    align-items: center;
    margin-left: 16px;
  }

  .current-route {
    font-size: 0.9em;
    color: var(--text-secondary);
    font-style: italic;
  }

  :global(body) {
    margin: 0;
    padding: 0;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, 'Open Sans', sans-serif;
    background-color: var(--bg-primary);
    color: var(--text-primary);
    overflow: hidden;
    position: fixed;
    width: 100%;
    height: 100%;
    touch-action: manipulation;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
  }

  :global(:root) {
    color-scheme: dark;
  }

  :global(*, *::before, *::after) {
    box-sizing: border-box;
  }

  .theme-toggle-container {
    margin-left: auto;
  }

  @media (max-width: 768px) {
    .app-layout,
    .app-content {
      flex-direction: column;
    }
  }
</style>
