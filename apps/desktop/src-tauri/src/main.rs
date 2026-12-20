#![windows_subsystem = "windows"]

use serde_json::{json, Value};
use std::{
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Read, Write},
    net::TcpStream,
    os::windows::{fs::OpenOptionsExt, process::CommandExt},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{mpsc, Mutex},
    time::Duration,
};
use tauri::{Manager, State};
use uuid::Uuid;

type Result<T> = std::result::Result<T, String>;

struct Backend {
    child: Child,
    token: String,
    port: u16,
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.child.stdin.take();
        for _ in 0..80 {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

impl Backend {
    fn start() -> Result<Self> {
        let exe = std::env::current_exe()
            .map_err(err)?
            .with_file_name("georag-api.exe");
        let child = Command::new(exe)
            .creation_flags(0x08000000)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(err)?;
        let mut api = Self {
            child,
            token: Uuid::new_v4().simple().to_string(),
            port: 0,
        };
        writeln!(api.child.stdin.as_mut().unwrap(), "{}", api.token).map_err(err)?;
        let mut out = BufReader::new(api.child.stdout.take().unwrap());
        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || {
            let mut line = String::new();
            let _ = out.read_line(&mut line);
            let _ = tx.send(line);
        });
        api.port = rx
            .recv_timeout(Duration::from_secs(20))
            .map_err(err)?
            .trim()
            .parse()
            .map_err(|_| "本地服务启动失败，请检查安装文件")?;
        Ok(api)
    }

    fn request(&self, payload: Option<Value>) -> Result<Value> {
        let mut conn =
            TcpStream::connect_timeout(&([127, 0, 0, 1], self.port).into(), Duration::from_secs(2))
                .map_err(err)?;
        conn.set_read_timeout(Some(Duration::from_secs(if payload.is_some() {
            240
        } else {
            32
        })))
        .map_err(err)?;
        let (route, body) = match payload {
            None => ("GET /status", String::new()),
            Some(data) => ("POST /library", data.to_string()),
        };
        write!(conn, "{route} HTTP/1.0\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", self.token, body.len()).map_err(err)?;
        let mut reply = String::new();
        conn.take(8 * 1024 * 1024)
            .read_to_string(&mut reply)
            .map_err(err)?;
        let (head, body) = reply.split_once("\r\n\r\n").ok_or("服务响应不完整")?;
        if !head.starts_with("HTTP/1.1 200 ") && !head.starts_with("HTTP/1.0 200 ") {
            return Err("本地服务拒绝请求".into());
        }
        serde_json::from_str(body).map_err(err)
    }
}

struct Desktop {
    api: Mutex<Option<Backend>>,
    config: PathBuf,
    selected: Mutex<PathBuf>,
    _lock: File,
}

#[tauri::command]
async fn probe(app: tauri::AppHandle) -> Result<Value> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<Desktop>();
        let mut api = state.api.lock().map_err(err)?;
        if api.is_none() {
            *api = Some(Backend::start()?);
        }
        let result = api.as_ref().unwrap().request(None);
        if result.is_err() {
            *api = None;
        }
        result
    })
    .await
    .map_err(err)?
}

#[tauri::command]
async fn library(app: tauri::AppHandle, action: String, args: Value) -> Result<Value> {
    let selected = if action == "preview" || action == "restore" {
        let dialog = rfd::AsyncFileDialog::new();
        let dialog = if action == "restore" {
            dialog.add_filter("GeoRAG 备份", &["grb"])
        } else {
            dialog.add_filter("研究资料", &["pdf", "docx", "txt", "md", "markdown"])
        };
        let Some(file) = dialog.pick_file().await else {
            return Ok(json!({"cancelled":true}));
        };
        local_drive(file.path())?;
        Some(file.path().to_owned())
    } else {
        None
    };
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<Desktop>();
        let root = data_path(&state.config)?;
        local_drive(&root)?;
        let mut api = state.api.lock().map_err(err)?;
        if api.is_none() {
            *api = Some(Backend::start()?);
        }
        let reply = api.as_ref().unwrap().request(Some(json!({
            "root":root,"action":action,"args":args,"selected":selected
        })))?;
        if let Some(message) = reply["error"].as_str() {
            return Err(message.to_string());
        }
        Ok(reply)
    })
    .await
    .map_err(err)?
}

fn data_path(config: &Path) -> Result<PathBuf> {
    let path = fs::read_to_string(config).map_err(err)?;
    if !Path::new(&path).is_absolute() {
        return Err("数据目录配置无效".into());
    }
    Ok(PathBuf::from(path))
}

fn destination(root: &Path, target: &str) -> Result<PathBuf> {
    local_drive(root)?;
    if !root.join(".georag-root").is_file() {
        return Err("找不到原工作区".into());
    }
    let path = match target {
        "root" => root.to_owned(),
        "originals" | "exports" | "backups" | "logs" => root.join(target),
        _ => return Err("不支持的位置".into()),
    };
    local_drive(&path)?;
    if !path.is_dir() {
        return Err("目录不存在，请检查数据盘".into());
    }
    Ok(path)
}

#[tauri::command]
fn open_location(state: State<Desktop>, target: String) -> Result<()> {
    use std::os::windows::ffi::OsStrExt;
    #[link(name = "shell32")]
    extern "system" {
        fn ShellExecuteW(
            hwnd: isize,
            verb: *const u16,
            file: *const u16,
            args: *const u16,
            dir: *const u16,
            show: i32,
        ) -> isize;
    }
    let root = data_path(&state.config)?;
    let path = if target == "attu" {
        destination(&root, "root")?;
        if !root.join("edu.pg").is_file() {
            return Err("未配置 edu_rag".into());
        }
        PathBuf::from("http://127.0.0.1:3010/#/connect?address=milvus%3A19530&database=default&auto_connect=true&readonly_mode=true")
    } else {
        destination(&root, &target)?
    };
    let file: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let null = std::ptr::null();
    // Only an existing fixed-drive directory or the fixed loopback Attu URL.
    if unsafe { ShellExecuteW(0, null, file.as_ptr(), null, null, 1) } <= 32 {
        return Err("无法打开，请检查资源管理器或默认浏览器".into());
    }
    Ok(())
}

#[tauri::command]
fn settings(state: State<Desktop>) -> Result<Value> {
    let configured = state.config.try_exists().map_err(err)?;
    let path = if configured {
        data_path(&state.config)?
    } else {
        state.selected.lock().map_err(err)?.clone()
    };
    let valid = !configured || (local_drive(&path).is_ok() && path.join(".georag-root").is_file());
    Ok(json!({"path":path,"configured":configured,"valid":valid}))
}

#[tauri::command]
async fn choose(state: State<'_, Desktop>) -> Result<Option<String>> {
    let Some(folder) = rfd::AsyncFileDialog::new()
        .set_title("选择空的本地数据目录")
        .pick_folder()
        .await
    else {
        return Ok(None);
    };
    let path = folder.path();
    validate(path)?;
    *state.selected.lock().map_err(err)? = path.to_owned();
    Ok(Some(path.to_string_lossy().into()))
}

fn local_drive(path: &Path) -> Result<()> {
    use std::os::windows::fs::MetadataExt;
    extern "system" {
        fn GetDriveTypeW(root: *const u16) -> u32;
    }
    let bytes = path.as_os_str().as_encoded_bytes();
    if !path.is_absolute() || bytes.get(1) != Some(&b':') || path.parent().is_none() {
        return Err("请选择本机磁盘上的独立文件夹".into());
    }
    let drive = [bytes[0] as u16, 58, 92, 0];
    // DRIVE_FIXED only. Reject junctions and synced reparse points as well.
    if unsafe { GetDriveTypeW(drive.as_ptr()) } != 3 {
        return Err("仅支持本地固定磁盘".into());
    }
    for parent in path.ancestors() {
        match fs::symlink_metadata(parent) {
            Ok(meta) if meta.file_attributes() & 0x400 != 0 => {
                return Err("请选择不含链接或重解析点的目录".into())
            }
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(err(e)),
            _ => {}
        }
    }
    Ok(())
}

fn validate(path: &Path) -> Result<()> {
    local_drive(path)?;
    if path.try_exists().map_err(err)? && fs::read_dir(path).map_err(err)?.next().is_some() {
        return Err("文件夹中已有内容，请新建空文件夹以保护原有数据".into());
    }
    Ok(())
}

fn initialize(config: &Path, root: &Path) -> Result<()> {
    if config.try_exists().map_err(err)? {
        return Err("已有配置，禁止覆盖".into());
    }
    validate(root)?;
    fs::create_dir_all(root).map_err(err)?;
    let marker = root.join(".georag-root");
    let mut created = Vec::new();
    let temp = config.with_extension(Uuid::new_v4().simple().to_string());
    let path = root.to_str().ok_or("路径编码无效")?;
    File::create_new(&marker).map_err(err)?;
    let result = (|| -> std::io::Result<()> {
        for name in [
            "originals",
            "exports",
            "backups",
            "logs",
            "tmp",
            "manifests",
        ] {
            let sub = root.join(name);
            fs::create_dir(&sub)?;
            created.push(sub);
        }
        let mut file = File::create_new(&temp)?;
        file.write_all(path.as_bytes())?;
        file.sync_all()?;
        drop(file);
        fs::hard_link(&temp, config)
    })();
    let _ = fs::remove_file(temp);
    if result.is_err() {
        for dir in created {
            let _ = fs::remove_dir(dir);
        }
        let _ = fs::remove_file(marker);
    }
    result.map_err(err)
}

#[tauri::command]
fn save(state: State<Desktop>, expected: String) -> Result<()> {
    let path = state.selected.lock().map_err(err)?;
    if path.as_path() != Path::new(&expected) {
        return Err("路径已变化，请重新确认".into());
    }
    initialize(&state.config, &path)
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let dir = app.path().app_local_data_dir()?;
            fs::create_dir_all(&dir)?;
            let lock = OpenOptions::new()
                .write(true)
                .create(true)
                .truncate(false)
                .share_mode(0)
                .open(dir.join("instance.lock"))?;
            let default = if Path::new("D:\\").is_dir() {
                PathBuf::from("D:\\GeoRAGData")
            } else {
                dir.join("data")
            };
            app.manage(Desktop {
                api: Mutex::new(None),
                config: dir.join("data.path"),
                selected: Mutex::new(default),
                _lock: lock,
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            settings,
            choose,
            save,
            probe,
            library,
            open_location
        ])
        .build(tauri::generate_context!())
        .expect("无法启动，检查是否已打开 GeoRAG 或目录不可写")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Ok(mut api) = app.state::<Desktop>().api.lock() {
                    *api = None;
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn initialize_once_without_overwriting() {
        let root = std::env::temp_dir().join(Uuid::new_v4().to_string());
        let config = root.join("data.path");
        let target = root.join("资料");
        initialize(&config, &target).unwrap();
        assert_eq!(data_path(&config).unwrap(), target);
        assert!(target.join("originals").is_dir());
        assert_eq!(destination(&target, "root").unwrap(), target);
        assert_eq!(
            destination(&target, "exports").unwrap(),
            target.join("exports")
        );
        for name in [
            "..",
            "backups/..",
            "edu.pg",
            "postgres17",
            "https://example.org",
        ] {
            assert!(destination(&target, name).is_err());
        }
        assert!(initialize(&config, &root.join("other")).is_err());
        assert!(validate(&target).is_err());
        assert!(validate(Path::new(r"\\server\remote")).is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
