import { Route, Routes, Link } from 'react-router-dom';
import { AppLayout } from '../layouts/AppLayout';
import { PlaceholderPage } from '../pages/PlaceholderPage';
import { ProvidersPage } from '../pages/ProvidersPage';
import { navigation } from './navigation';

export function AppRoutes() {
  return <Routes><Route element={<AppLayout/>}>{navigation.map(item => <Route key={item.path} path={item.path} element={<PlaceholderPage title={item.label} description={item.description}/>}/>)}<Route path="/providers" element={<ProvidersPage/>}/><Route path="*" element={<section className="panel"><h1>Page not found</h1><Link to="/">Return to Dashboard</Link></section>}/></Route></Routes>;
}
