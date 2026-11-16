import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ProvidersPage } from './ProvidersPage';

beforeEach(()=>vi.restoreAllMocks());
it('keeps operator token in session state and loads actual connection responses', async()=>{
  const fetcher=vi.fn().mockResolvedValue({ok:true,json:async()=>[{id:'connection',provider_id:'provider',name:'Test Sandbox',status:'CONNECTED',environment:'SANDBOX',capabilities:['transaction_search'],last_successful_sync:null,last_sync_status:null}]});
  vi.stubGlobal('fetch',fetcher);
  render(<ProvidersPage/>);
  fireEvent.change(screen.getByLabelText('Development operator token'),{target:{value:'operator-secret'}});
  fireEvent.click(screen.getByRole('button',{name:'Load connections'}));
  expect(await screen.findByText('Test Sandbox')).toBeInTheDocument();
  expect(fetcher.mock.calls[0][1].headers.Authorization).toBe('Bearer operator-secret');
  expect(document.body.textContent).not.toContain('operator-secret');
  expect(localStorage.length).toBe(0);
});
it('shows safe API errors without displaying invented provider data',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:false,json:async()=>({error:{message:'Valid development access token required'}})}));
  render(<ProvidersPage/>);
  fireEvent.change(screen.getByLabelText('Development operator token'),{target:{value:'invalid'}});
  fireEvent.click(screen.getByRole('button',{name:'Load connections'}));
  expect(await screen.findByRole('status')).toHaveTextContent('Valid development access token required');
  expect(screen.queryByText('CONNECTED')).not.toBeInTheDocument();
});
