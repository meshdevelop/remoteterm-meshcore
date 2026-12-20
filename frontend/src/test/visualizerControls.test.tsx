import { fireEvent, render, screen } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { VisualizerControls } from '../components/visualizer/VisualizerControls';

function renderControls(
  historical = false,
  showFilterShield = true,
  setShowFilterShield = vi.fn(),
  overrides: Partial<ComponentProps<typeof VisualizerControls>> = {}
) {
  return render(
    <VisualizerControls
      showControls
      setShowControls={vi.fn()}
      showLegend
      setShowLegend={vi.fn()}
      showAmbiguousPaths={false}
      setShowAmbiguousPaths={vi.fn()}
      showAmbiguousNodes={false}
      setShowAmbiguousNodes={vi.fn()}
      useAdvertPathHints={false}
      setUseAdvertPathHints={vi.fn()}
      collapseLikelyKnownSiblingRepeaters={false}
      setCollapseLikelyKnownSiblingRepeaters={vi.fn()}
      splitAmbiguousByTraffic={false}
      setSplitAmbiguousByTraffic={vi.fn()}
      observationWindowSec={5}
      setObservationWindowSec={vi.fn()}
      pruneStaleNodes
      setPruneStaleNodes={vi.fn()}
      pruneStaleMinutes={10}
      setPruneStaleMinutes={vi.fn()}
      showFilterShield={showFilterShield}
      setShowFilterShield={setShowFilterShield}
      letEmDrift={false}
      setLetEmDrift={vi.fn()}
      autoOrbit={false}
      setAutoOrbit={vi.fn()}
      chargeStrength={-100}
      setChargeStrength={vi.fn()}
      particleSpeedMultiplier={1}
      setParticleSpeedMultiplier={vi.fn()}
      nodeCount={0}
      linkCount={0}
      onExpandContract={vi.fn()}
      onClearAndReset={vi.fn()}
      historical={historical}
      {...overrides}
    />
  );
}

describe('VisualizerControls', () => {
  it('allows clearing numeric inputs while editing', () => {
    renderControls();

    const observationInput = screen.getByLabelText('Ack/echo listen window:') as HTMLInputElement;
    const pruneInput = screen.getByLabelText('Window:') as HTMLInputElement;

    fireEvent.change(observationInput, { target: { value: '' } });
    fireEvent.change(pruneInput, { target: { value: '' } });

    expect(observationInput.value).toBe('');
    expect(pruneInput.value).toBe('');
  });

  it('hides live-only controls for a historical snapshot', () => {
    renderControls(true);

    expect(screen.getByText(/^Repulsion/)).toBeInTheDocument();
    for (const label of [
      'Ack/echo listen window:',
      /Only show recently heard/,
      /drift$/,
      /^Packet speed/,
      'Clear & Reset',
    ]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
  });

  it('shows the shield legend and toggle for live traffic', () => {
    const setShowFilterShield = vi.fn();
    renderControls(false, true, setShowFilterShield);
    expect(screen.getByText('Shield')).toBeInTheDocument();
    expect(screen.getByText('Geofenced')).toBeInTheDocument();
    expect(screen.getByText('Repeated hop')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show filter shield' }));
    expect(setShowFilterShield).toHaveBeenCalledWith(false);
  });

  it('hides the shield for historical snapshots and when switched off', () => {
    renderControls(true);
    expect(screen.queryByText('Shield')).not.toBeInTheDocument();
    expect(screen.queryByText('Show filter shield')).not.toBeInTheDocument();
  });

  it('hides the shield legend when the shield is off', () => {
    renderControls(false, false);
    expect(screen.queryByText('Shield')).not.toBeInTheDocument();
    expect(screen.getByText('Show filter shield')).toBeInTheDocument();
  });

  it('shows the legend without the controls, and hides it on its own', () => {
    const setShowLegend = vi.fn();
    const { rerender } = renderControls(false, true, vi.fn(), {
      showControls: false,
      setShowLegend,
    });
    expect(screen.getByText('Packets')).toBeInTheDocument();
    expect(screen.queryByLabelText('Ack/echo listen window:')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('checkbox', { name: 'Show legend' }));
    expect(setShowLegend).toHaveBeenCalledWith(false);

    rerender(<></>);
    renderControls(false, true, vi.fn(), { showLegend: false });
    expect(screen.queryByText('Packets')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Ack/echo listen window:')).toBeInTheDocument();
  });
});
