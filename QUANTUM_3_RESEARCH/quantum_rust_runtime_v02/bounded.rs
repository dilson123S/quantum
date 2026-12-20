use std::sync::{Mutex,mpsc::{sync_channel,SyncSender,Receiver}};
use std::time::Duration;
struct Pipe{tx:SyncSender<u64>,rx:Mutex<Receiver<u64>>}
#[no_mangle] pub extern "C" fn new_pipe()->*mut std::ffi::c_void{
 let (tx,rx)=sync_channel(1);Box::into_raw(Box::new(Pipe{tx,rx:Mutex::new(rx)})).cast()
}
#[no_mangle] pub unsafe extern "C" fn push(p:*mut std::ffi::c_void,seq:u64)->bool{
 let q=&*(p as *const Pipe);q.tx.try_send(seq).is_ok()
}
#[no_mangle] pub unsafe extern "C" fn pop(p:*mut std::ffi::c_void)->u64{
 let q=&*(p as *const Pipe);
 q.rx.lock().unwrap().recv_timeout(Duration::from_millis(20)).unwrap_or(0)
}
#[no_mangle] pub unsafe extern "C" fn drop_pipe(p:*mut std::ffi::c_void){drop(Box::from_raw(p as *mut Pipe))}
