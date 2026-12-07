<script lang="ts">
    import { onMount } from 'svelte';
    import { fetchAnalyticsSummary } from '$lib/api/rest.svelte';
    import { formatNumber } from '$lib/utils/utils';

    interface Props {
        constitutionId: string;
    }

    let { constitutionId }: Props = $props();

    let isLoading = $state(true);
    let error = $state<string | null>(null);
    let analyticsData = $state<{
        views: number;
        downloads: number;
        stars: number;
        uses: number;
        engagement_score: number;
        views_trend: Record<string, number>;
    } | null>(null);
    let period = $state<'day' | 'week' | 'month'>('week');

    let trendPoints = $derived.by(() => {
        const trend = analyticsData?.views_trend ?? {};
        const entries = Object.entries(trend);
        if (entries.length === 0) return '';
        const sliceCount = period === 'day' ? 2 : period === 'week' ? 7 : entries.length;
        const sliced = entries.slice(-sliceCount);
        const maxVal = Math.max(1, ...sliced.map(([, v]) => Number(v) || 0));
        return sliced
            .map(([, v], idx) => {
                const x = sliced.length === 1 ? 200 : (idx / (sliced.length - 1)) * 400;
                const y = 110 - ((Number(v) || 0) / maxVal) * 95;
                return `${x.toFixed(1)},${y.toFixed(1)}`;
            })
            .join(' ');
    });

    async function loadAnalytics() {
        isLoading = true;
        error = null;
        try {
            analyticsData = await fetchAnalyticsSummary(constitutionId);
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        } finally {
            isLoading = false;
        }
    }

    function changePeriod(newPeriod: 'day' | 'week' | 'month') {
        period = newPeriod;
    }

    function getEngagementLevel(score: number): string {
        if (score >= 8) return 'Exceptional';
        if (score >= 6) return 'High';
        if (score >= 4) return 'Good';
        if (score >= 2) return 'Moderate';
        return 'Low';
    }

    onMount(() => {
        loadAnalytics();
    });
</script>

<div class="analytics-dashboard">
    <header class="dashboard-header">
        <h2>Performance Analytics</h2>
        <div class="period-selector">
            <button type="button" class:active={period === 'day'} onclick={() => changePeriod('day')}>
                24 Hours
            </button>
            <button type="button" class:active={period === 'week'} onclick={() => changePeriod('week')}>
                Week
            </button>
            <button type="button" class:active={period === 'month'} onclick={() => changePeriod('month')}>
                Month
            </button>
        </div>
    </header>

    {#if isLoading}
        <div class="loading-state"><p>Loading analytics data...</p></div>
    {:else if error}
        <div class="error-state">
            <p>Error: {error}</p>
            <button type="button" onclick={loadAnalytics}>Retry</button>
        </div>
    {:else if analyticsData}
        <div class="metrics-grid">
            <div class="metric-card">
                <h3>Views</h3>
                <div class="metric-value">{formatNumber(analyticsData.views)}</div>
            </div>
            <div class="metric-card">
                <h3>Downloads</h3>
                <div class="metric-value">{formatNumber(analyticsData.downloads)}</div>
            </div>
            <div class="metric-card">
                <h3>Stars</h3>
                <div class="metric-value">{formatNumber(analyticsData.stars)}</div>
            </div>
            <div class="metric-card">
                <h3>MCP Uses</h3>
                <div class="metric-value">{formatNumber(analyticsData.uses)}</div>
            </div>
        </div>

        <div class="chart-container">
            <h3>Views Trend</h3>
            <svg viewBox="0 0 400 120" class="trend-svg" aria-label="Views trend chart">
                {#if trendPoints}
                    <polyline
                        fill="none"
                        stroke="#7c3aed"
                        stroke-width="2.5"
                        points={trendPoints}
                    />
                {/if}
            </svg>
        </div>

        <div class="engagement-section">
            <h3>Engagement Score</h3>
            <p class="engagement-level">
                <strong>{analyticsData.engagement_score.toFixed(1)}/10</strong>
                ({getEngagementLevel(analyticsData.engagement_score)})
            </p>
        </div>
    {/if}
</div>

<style lang="scss">
    @use '../styles/mixins' as *;

    .analytics-dashboard {
        @include base-card();
        padding: var(--space-md);
    }

    .dashboard-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: var(--space-md);

        h2 {
            font-size: 1.2rem;
            margin: 0;
        }
    }

    .period-selector {
        display: flex;
        gap: 4px;

        button {
            padding: 5px 10px;
            background-color: var(--bg-surface);
            color: var(--text-primary);
            border: 1px solid var(--input-border);
            border-radius: var(--radius-sm);
            font-size: 0.8rem;
            cursor: pointer;

            &.active {
                background-color: var(--primary);
                color: white;
                border-color: var(--primary);
            }
        }
    }

    .metrics-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
        gap: var(--space-sm);
        margin-bottom: var(--space-md);
    }

    .metric-card {
        padding: var(--space-sm);
        background-color: var(--bg-elevated);
        border-radius: var(--radius-sm);
        text-align: center;

        h3 {
            font-size: 0.85rem;
            color: var(--text-secondary);
            margin: 0 0 4px 0;
        }

        .metric-value {
            font-size: 1.3rem;
            font-weight: 700;
        }
    }

    .trend-svg {
        width: 100%;
        height: 120px;
        background-color: var(--bg-elevated);
        border-radius: var(--radius-sm);
    }
</style>
